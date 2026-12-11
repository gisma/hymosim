# Model families and public method references

The implemented dynamic-model adapter is Itzi event surface-water routing.
Generic model integration, forcing, run control and numerical checks belong in
HyMoSim. Regional monitoring plans, instrument counts, site selections and project
funding concepts are outside this public core document.

## Implementation boundary

| Family | Current status |
|---|---|
| Event surface-water routing | Itzi adapter implemented; provisional case/forcing choices require review |
| Continuous conceptual water balance | Planned; no continuous GR5H, CMF or HBV-light execution is claimed |
| Stand-scale evapotranspiration | Method comparison only; no executable integration claimed |
| Groundwater/mire models | Method comparison only; no executable integration claimed |
| Morphodynamics/structures | Outside the current implemented event scope |

Scientific purpose, data requirements, calibration and evaluation must be agreed
before adding an adapter. Model choice and operating parameters are application
choices; a public model citation does not imply implementation or validation.
See [scientific scope](../../SCIENCE.md).

## Public references retained from the method review

These links are references, not statements of current product availability or
licence clearance. Software licences and provider terms must be checked for the
actual version used. Regional rankings and private planning evidence are omitted.

- [NW-FVA IKSP-Burgwald](https://www.nw-fva.de/forschen/projekte/iksp-burgwald)
- [Hessen-Forst model operation](https://www.hessen-forst.de/wald/forstlicher-modellbetrieb-klimaschutz-plus)
- [HLUG station page](http://www.hlug.de/static/pegel/static/stat_121731.htm?entryparakey=W)
- [wasim.ch 11.00.00](http://www.wasim.ch/en/products/model_r11-00-00.htm)
- [LUCHEM I](https://pubs.usgs.gov/publication/70035966)
- [LUCHEM III](https://openresearch-repository.anu.edu.au/bitstream/1885/57021/2/01_Huisman_Assessing_the_impact_of_land_2009.pdf)
- [NW-FVA PDF](https://www.nw-fva.de/fileadmin/nwfva/publikationen/pdf/sutmoller_2018_einfluss_von_forstlicher.pdf)
- [Frontiers](https://www.frontiersin.org/articles/10.3389/ffgc.2023.1186304)
- [UFZ mHM](https://www.ufz.de/index.php?en=40114)
- [git.ufz.de](https://git.ufz.de/mhm)
- [Wflow docs](https://deltares.github.io/Wflow.jl/dev)
- [van Verseveld et al. 2024, GMD](https://gmd.copernicus.org/articles/17/3199/2024/gmd-17-3199-2024.pdf)
- [HLNUG Jahresbericht 2009](https://www.hlnug.de/fileadmin/dokumente/das_hlnug/jahresberichte/2009/jb2009_055-062_W3_Brahmer.pdf)
- [HLNUG flyer](https://www.hlnug.de/fileadmin/dokumente/wasser/hochwasser/Flyer/Flyer_LARSIM_2016.pdf)
- [LfU Bayern 2025](https://www.lfu.bayern.de/pressemitteilungen/archiv/c/2089817/17-25-austausch-zur-weiterentwicklung-hochwasservorhersage)
- [HLNUG JB 2018](https://www.hlnug.de/fileadmin/dokumente/das_hlnug/jahresberichte/2018/Seiten_aus_Jahresbericht_2018_5_W3_Regionalisierung_Mittel-_und_Niedrigwasser.pdf)
- [HydPy-L](https://hydpy-dev.github.io/hydpy/6/HydPy-L.html)
- [PyPI](https://pypi.org/project/HydPy/3.0.1/)
- [GitHub](https://github.com/swat-model/swatplus)
- [ecosyste.ms](https://ost.ecosyste.ms/projects/350831)
- [lisflood-code](https://github.com/ec-jrc/lisflood-code)
- [CSDMS](https://csdms.colorado.edu/wiki/Model:LISFLOOD)
- [EFAS 2024](https://european-flood.emergency.copernicus.eu/sites/default/files/AM/AM2024/OS%20LISFLOOD%20hydrological%20model.pdf)
- [CWatM source](https://cwatm.iiasa.ac.at/91_sourcecode.html)
- [PREVAH Part III](https://dviviroli.github.io/documents/Viviroli_et_al_2007_GB_P40_III.pdf)
- [CRAN airGR](https://cran.r-project.org/web/packages/airGR/)
- [UZH](https://www.geo.uzh.ch/en/units/h2k/hbv-model)
- [HEC policy, archived 2016](https://webarchive.library.unt.edu/web/20161020220027/http://www.hec.usace.army.mil/software/distribution_policy.aspx)
- [CRAN](https://search.r-project.org/CRAN/packages/LWFBrook90R/index.html)
- [Schmidt-Walter et al. 2020](https://research-collection.ethz.ch/handle/20.500.11850/417994)
- [CSDMS](https://csdms.colorado.edu/wiki/Model:MODFLOW_6)
- [USGS](https://www.usgs.gov/index.php/software/modflow-6-usgs-modular-hydrologic-model)
- [HESS preprint hess-2020-172](https://hess.copernicus.org/preprints/hess-2020-172/hess-2020-172.pdf)
- [HESS 2026](https://hess.copernicus.org/articles/30/6019/2026/)
- [GMD 2017](https://gmd.copernicus.org/articles/10/1835/2017/gmd-10-1835-2017.pdf)
- [GitHub](https://github.com/ItziModel/itzi/)
- [GMD 2021](https://gmd.copernicus.org/articles/14/3577/2021/)
- [ETH Research Collection](https://www.research-collection.ethz.ch/items/60320979-e561-4ff0-a7cb-50cac548b241)
- [Coulthard et al. 2013](https://hull-repository.worktribe.com/output/368990)
- [SourceForge](https://sourceforge.net/projects/caesar-lisflood/)
