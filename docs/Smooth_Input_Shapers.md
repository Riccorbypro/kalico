# Smooth XY input shapers

The smooth shaper port includes the built-in `smooth_zv`, `smooth_mzv`,
`smooth_ei`, `smooth_2hump_ei`, `smooth_zvd_ei`, and `smooth_si` presets
from Kalico bleeding-edge-v2. Use them independently on X and Y, including
alongside an ordinary pulse shaper on the other axis.

For a smooth type, set `smoother_freq_x` or `smoother_freq_y` in
`[input_shaper]`. In `SET_INPUT_SHAPER`, the corresponding
`SMOOTHER_FREQ_X` / `SMOOTHER_FREQ_Y` argument takes precedence over its
`SHAPER_FREQ_X` / `SHAPER_FREQ_Y` alias. Ordinary shaper types use the
ordinary frequency option first. A frequency of zero disables the axis filter.

`SHAPER_CALIBRATE` evaluates both kinds of filter, applies its recommendation,
and stages the selected type and frequency for `SAVE_CONFIG`. ShakeTune's
`AXES_SHAPER_CALIBRATION` can report the same candidate types and their
frequencies. To use a specific ShakeTune result, set the type and matching
frequency in `[input_shaper]`.

The port changes toolhead shaping and calibration. It uses the regular MCU step
protocol and the existing extruder pressure advance implementation.
