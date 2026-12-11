#!/usr/bin/env bash
set -euo pipefail

case_dir=$1
itzi=$2
source=$3
rate=$4
infiltration=$5

for name in elevation manning boundary initial_depth; do
  r.in.gdal --quiet input="$case_dir/$name.tif" output="$name"
done
# boundary values (water depth held at type-4 outlet cells); cases from before 30 Nov 2026 have none
if [[ -f "$case_dir/boundary_value.tif" ]]; then
  r.in.gdal --quiet input="$case_dir/boundary_value.tif" output=boundary_value
fi
r.in.gdal --quiet input="$case_dir/mask.tif" output=active_domain
g.region raster=elevation
r.mask --quiet raster=active_domain

if [[ "$source" == synthetic ]]; then
  r.mapcalc --quiet expression="rain_pulse = double($rate)"
  r.mapcalc --quiet expression="rain_zero = double(0)"
  for map in rain_pulse rain_zero; do
    r.out.gdal -cm --quiet input="$map" output="$map.tif" type=Float64 nodata=-9999 createopt=COMPRESS=DEFLATE
  done
else
  while IFS='|' read -r name raster; do
    # -o: event products are ESRI ASCII on the case grid without a CRS file
    r.in.gdal -o --quiet input="$raster" output="$name"
  done < imports.txt
  # catchment-mean rates (mm/h), identical to the LISFLOOD-FP forcing; exported like the pulse maps
  while IFS='|' read -r name rate; do
    r.mapcalc --quiet expression="$name = double($rate)"
    r.out.gdal -cm --quiet input="$name" output="$name.tif" type=Float64 nodata=-9999 createopt=COMPRESS=DEFLATE
  done < <(cat constants.txt 2>/dev/null || true)
fi
if [[ "$infiltration" != 0 && "$infiltration" != 0.0 ]]; then
  r.mapcalc --quiet expression="infiltration_rate = double($infiltration)"
fi
t.create --quiet output=precipitation type=strds temporaltype=absolute \
  title="Pilot rainfall" description="Rainfall rate used by this run"
t.register --quiet type=raster input=precipitation separator=pipe file=register.txt
t.rast.list input=precipitation columns=name,start_time,end_time > grass_forcing.txt
"$itzi" run itzi.ini

t.rast.list -u input=pilot_water_surface_elevation columns=name,start_time order=start_time separator=pipe > depth_maps.txt
r.out.gdal -cm --quiet input=pilot_water_depth_max output=maximum_water_depth_m.tif \
  type=Float32 nodata=-9999 createopt=COMPRESS=DEFLATE
mkdir depth
index=0
while IFS='|' read -r map time; do
  printf -v frame '%03d' "$index"
  r.mapcalc --quiet --overwrite expression="depth_export = max(double($map) - elevation, 0)"
  r.out.gdal -cm --quiet input=depth_export output="depth/$frame.tif" type=Float64 \
    nodata=-9999 createopt=COMPRESS=DEFLATE
  printf '%s\n' "$time" >> depth_times.txt
  index=$((index + 1))
done < depth_maps.txt

# edge flows qx, qy (m3/s, positive east and south) at the same output times, null -> 0
for var in qx qy; do
  mkdir "$var"
  t.rast.list -u input="pilot_$var" columns=name,start_time order=start_time separator=pipe > "${var}_maps.txt"
  index=0
  while IFS='|' read -r map time; do
    printf -v frame '%03d' "$index"
    r.mapcalc --quiet --overwrite expression="flow_export = if(isnull($map), 0, double($map))"
    r.out.gdal -cm --quiet input=flow_export output="$var/$frame.tif" type=Float64 \
      nodata=-9999 createopt=COMPRESS=DEFLATE
    printf '%s\n' "$time" >> "${var}_times.txt"
    index=$((index + 1))
  done < "${var}_maps.txt"
done
