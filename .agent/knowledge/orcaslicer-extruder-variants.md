# Extruder variants: several values per setting in one filament preset

- OrcaSlicer's library profiles (`Generic PLA @System` and others, in v2.5.0, v2.5.4 and `main`) list six variants in `filament_extruder_variant`: Direct Drive and Bowden, each Standard, High Flow and Extra High Flow. The material editor shows them as tabs.
- Settings in `filament_options_with_variant` (`PrintConfig.cpp`) have a value per variant: flow ratio, max volumetric speed, pressure advance (adaptive too), nozzle temperatures and their recommended range, fan min and max speed, every retraction override, air filtration, multi-tool ramming. Plate temperatures, the other cooling settings and shrinkage have one.
- `config_value` gives them as `0.98,0.98,...`, unset overrides as `nil,nil,...` and text as `"a";"b"`. A preset saved in OrcaSlicer 2.5.4 has lists (`["0.98", "0.98", ...]`), also for settings nobody touched (`tests/fixtures/orcaslicer-2.5.4-preset.json`).
- A preset with a single value (`["0.93"]`) loads as that value in every variant (seen live on 2.5.4).
