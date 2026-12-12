# HyMoSim scientific scope

HyMoSim is a workflow framework designed for reuse in other catchments. It integrates
sources and external models; it is not itself a universal calibrated hydrological
model. Regional assumptions and validation belong to the selected application.
The first reference is BurgwaldHydro (private regional application).

## Quantities and evidence

Distinguish observations, derived quantities, simulations and forecasts. Store
units, interval/issue/validity times, CRS/grid support, spatial/temporal coverage,
dataset identifiers and provenance where they affect the calculation. A registered
source, available directory, passing budget or HTTP response does not prove complete
input coverage, a verified field installation or agreement with observations.

Physical instrument positions, reviewed observation assignments, model-reference
sites, snapped calculation cells and catchments are separate objects. Unknown
positions remain unknown. Device suffixes or gateway reception do not establish
sensor deployment. Stage derivation requires reviewed assignments, relevant datum
geometry and validity; calendar-day inventory dates do not establish exact sensing
times. Observed discharge/rating validation is not implemented.

## Rainfall and forcing

The independent adapter supplies public DWD station, radar and ICON products through
small exported interfaces. Preserve product-specific units, interval conventions,
source grid and issue time. Depth-to-rate conversion uses the represented interval;
fine display grids do not create source-scale information. The operational ICON
consumer requires 193 cumulative values at 15-minute leads over 48 h, giving 192
depths, and checks bundle identity, payload, time, units and grid order.

Native-triangle overlap supports area-weighted charts. Model-cell assignment and
five-minute forcing use a different spatial operation. These roles must not be
presented as interchangeable measurements. Gross rainfall precedes infiltration;
effective rainfall is the prepared model forcing after the selected losses.

## Implemented infiltration and hydraulic routing

The current Itzi workflow can use spatial Green-Ampt rainfall preprocessing or a
constant-capacity comparison, including zero. The test pulse has zero infiltration.
The implemented Green-Ampt branch removes rainfall losses before hydraulic routing;
it does not implement run-on reinfiltration, soil redistribution, groundwater,
evapotranspiration or a continuous soil-water balance.

Prepared products record conductivity, suction-deficit and imperviousness parameters.
The initial moisture proxy and regional texture/roughness mappings are provisional.
An ordinary event starts cumulative infiltration at the selected window; a subset
of a prepared effective-rain product retains its preceding infiltration history.
The hydraulic solver applies no second Green-Ampt loss. Parameter rasters are not
maps of actual infiltrated water or measured current soil moisture.

Itzi routes surface water over the prepared terrain, initial state and boundaries.
An inventory culvert is not automatically an active hydraulic structure. A closed
water budget with zero outlet discharge requires interpretation of rainfall,
losses and outlet configuration; budget closure alone is not validation.

## Recurring operation and hydrological state

Recurring operational forecast scheduling and 48-hour Itzi runs are implemented.
A repeating forecast schedule is distinct from a long-term water-balance model
that advances soil, groundwater and evapotranspiration states across forecast
cycles. The current implemented routing/Green-Ampt scope remains as stated above;
the schedule is not evidence that GR5H, CMF or HBV-light adapters exist.

## Time scales and result interpretation

Solver maximum step, saved hydraulic frames and presentation intervals are separate.
The default maximum solver step is 0.25 s; hydraulic/rainfall artifacts can retain five-minute
support. Display offers 15 min, 30 min, 1 h and 24 h: rainfall layers sum represented
intervals, hydraulic maps are snapshots, and whole-run rain/infiltration totals are
static. Aggregating display does not change model equations or recompute routing.

Continuous GR5H, CMF, HBV-light, calibrated observed-flow evaluation and additional
sensor readers remain planned where recorded. Reuse in another catchment requires
source coverage, explicit regional parameters, consistent interfaces and appropriate
scientific evaluation. An independent real-catchment transfer remains to be demonstrated.
See the regional source/literature catalog (private regional application)
and [the model matrix (implemented and planned)](analysis/modelling/MODEL_MATRIX.md).

## Anchor validation boundary

Software checks distinguish malformed forcing from scientific model uncertainty.
Supported forecast accumulation units are mm and their liquid-water-equivalent
kg m-2 spellings; interval payloads remain mm. Signed drops beyond documented GRIB
packing tolerance are invalid. Small permitted packing drops are clipped to zero
using the existing upstream convention. A nonzero initial accumulation is retained
and excluded by interval differencing. These checks do not validate forecast skill.

Reference-event selection is now explicit at preparation. Existing application
recipes preserve their documented UTC convention. Existing texture, Manning and
quality-filter presets are unchanged working assumptions, not universally validated
parameters. New source acquisition and long-term soil/ET/groundwater state models
are outside this anchor change. See [the anchor report](docs/anchor_0.1.0.md).
