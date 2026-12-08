import os
import pathlib
import typing
from types import MethodType, SimpleNamespace

import numpy as np
import pytest
from klippy_testing import PrinterShim

from klippy import chelper
from klippy.extras import input_shaper, shaper_calibrate, shaper_defs
from klippy.gcode import CommandError, GCodeDispatch


def test_smoother_apply_and_toggle_updates_native_scan_windows(
    config_root: typing.Annotated[
        pathlib.Path, "test_configs/input_shaper_save"
    ],
):
    # The X and Y filters share CoreXY motor kinematics.
    ffi, lib = chelper.get_ffi()
    corexy = ffi.gc(lib.corexy_stepper_alloc(b"+"), lib.free)
    filtered = ffi.gc(lib.input_shaper_alloc(), lib.free)
    assert lib.input_shaper_set_sk(filtered, corexy) == 0
    with PrinterShim({"config_file": str(config_root / "printer.cfg")}) as p:
        config = p.load_config().getsection("input_shaper")
        x = input_shaper.AxisInputShaper("x", config)
        y = input_shaper.AxisInputShaper("y", config)
        assert x.set_shaper_kinematics(filtered)
        assert y.set_shaper_kinematics(filtered)
        get_pre = lib.itersolve_get_gen_steps_pre_active
        get_post = lib.itersolve_get_gen_steps_post_active
        old_window = (get_pre(filtered), get_post(filtered))
        assert min(old_window) > 0

        x.disable_shaping()
        y.disable_shaping()
        assert x.set_shaper_kinematics(filtered)
        assert y.set_shaper_kinematics(filtered)
        assert get_pre(filtered) == get_post(filtered) == 0
        x.enable_shaping()
        y.enable_shaping()
        assert x.set_shaper_kinematics(filtered)
        assert y.set_shaper_kinematics(filtered)
        assert (get_pre(filtered), get_post(filtered)) == pytest.approx(
            old_window
        )

        gcode = p.lookup_object("gcode")
        gcode.create_gcode_command = MethodType(
            GCodeDispatch.create_gcode_command, gcode
        )
        cmd = gcode.create_gcode_command(
            "SET_INPUT_SHAPER",
            "SET_INPUT_SHAPER SHAPER_TYPE_X=ei SHAPER_FREQ_X=60",
            {"SHAPER_TYPE_X": "ei", "SHAPER_FREQ_X": "60"},
        )
        x.update(cmd)
        assert x.set_shaper_kinematics(filtered)
        assert x.smoother is None
        assert x.params.get_status()["shaper_freq"] == "60.000"

        # SHAPER_CALIBRATE uses SHAPER_FREQ_X for both types. It must update
        # the smoother without changing the Y filter.
        class Apply:
            def cmd_SET_INPUT_SHAPER(self, gcmd):
                x.update(gcmd)
                y.update(gcmd)
                assert x.set_shaper_kinematics(filtered)
                assert y.set_shaper_kinematics(filtered)

        printer = SimpleNamespace(
            lookup_object=p.lookup_object, command_error=CommandError
        )
        shaper_calibrate.ShaperCalibrate(printer).apply_params(
            Apply(), "x", "smooth_mzv", 56.0
        )
        assert x.params.get_status()["smoother_freq"] == "56.000"
        assert x.smoother is not None
        assert y.params.get_status()["shaper_freq"] == "40.000"


def test_smoothers_are_offered_to_calibration_clients():
    calibration = shaper_calibrate.ShaperCalibrate(None)
    freq = np.linspace(0.0, 200.0, 201)
    psd = 0.001 + np.exp(-(((freq - 57.0) / 3.0) ** 2))
    data = shaper_calibrate.CalibrationData(
        freq, psd, psd * 0.8, psd * 0.1, psd * 0.1
    )
    best, results = calibration.find_best_shaper(
        data, shaper_freqs=(25.0, 90.0, 1.0), max_freq=200.0
    )
    by_name = {row.name: row for row in results}
    assert {
        "smooth_zv",
        "smooth_mzv",
        "smooth_ei",
        "smooth_2hump_ei",
        "smooth_zvd_ei",
        "smooth_si",
        "mzv",
        "3hump_ei",
    } <= by_name.keys()
    assert best.name in by_name
    for name in ("smooth_mzv", "smooth_ei"):
        result = by_name[name]
        assert np.isfinite(result.vals).all()
        assert result.vals.shape == freq.shape
        assert result.vals[57] < 0.3
        assert result.max_accel > 0.0


def test_native_smoother_preserves_positions_and_smooths_a_cruise_corner():
    ffi, lib = chelper.get_ffi()
    frequency = 25.0
    step_dist = 0.0025
    clock_frequency = 16000000.0
    with open(os.devnull, "wb") as fd:
        sq = ffi.gc(
            lib.serialqueue_alloc(fd.fileno(), b"f", 0, b"smoother_test"),
            lib.serialqueue_free,
        )
        try:
            manager = ffi.gc(
                lib.steppersyncmgr_alloc(), lib.steppersyncmgr_free
            )
            sync = lib.steppersyncmgr_alloc_steppersync(manager)
            emitter = lib.steppersync_alloc_syncemitter(sync, b"x", 1)
            queue = lib.syncemitter_get_stepcompress(emitter)
            lib.stepcompress_fill(queue, 1, 400, 1, 2)
            lib.steppersync_setup_movequeue(sync, sq, 1024)
            lib.steppersync_set_time(sync, 0.0, clock_frequency)
            trapq = ffi.gc(lib.trapq_alloc(), lib.trapq_free)
            lib.trapq_append(
                trapq,
                1.0,
                0.05,
                0.2,
                0.05,
                0.0,
                0.0,
                0.0,
                1.0,
                0.0,
                0.0,
                0.0,
                200.0,
                4000.0,
            )
            axis = ffi.gc(lib.cartesian_stepper_alloc(b"x"), lib.free)
            filtered = ffi.gc(lib.input_shaper_alloc(), lib.free)
            assert lib.input_shaper_set_sk(filtered, axis) == 0
            coeffs, duration = shaper_defs.get_mzv_smoother(
                frequency, normalize_coeffs=False
            )
            assert (
                lib.input_shaper_set_smoother_params(
                    filtered, b"x", len(coeffs), coeffs, duration
                )
                == 0
            )
            lib.itersolve_set_trapq(filtered, trapq, step_dist)
            lib.syncemitter_set_stepper_kinematics(emitter, filtered)
            assert (
                lib.steppersyncmgr_gen_steps(manager, 1.4, 1.4, 0.0) == ffi.NULL
            )

            def position(t):
                clock = round(t * clock_frequency)
                return (
                    lib.stepcompress_find_past_position(queue, clock)
                    * step_dist
                )

            # A constant-velocity path should be undisturbed. At the corner
            # the polynomial filter should round the acceleration transition.
            assert position(1.15) == pytest.approx(25.0, abs=0.01)
            corner = position(1.05)
            assert 5.001 < corner < 5.5
            assert position(1.35) == pytest.approx(50.0, abs=0.01)
        finally:
            lib.serialqueue_exit(sq)
