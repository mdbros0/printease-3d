from printhub.gcode_settings import parse_settings

BLOCK = """G1 X1
; CONFIG_BLOCK_START
; layer_height = 0.2
; wall_loops = 3
; sparse_infill_density = 15%
; sparse_infill_pattern = gyroid
; nozzle_temperature = 220,220
; curr_bed_type = Textured PEI Plate
; textured_plate_temp = 55,55
; hot_plate_temp = 60,60
; print_settings_id = 0.20 Balanced – PrintEase
; filament_settings_id = "Elegoo PLA @ECC2";"Elegoo PLA @ECC2"
; unrelated_key = 1
; CONFIG_BLOCK_END
"""


def test_parses_config_block():
    s = parse_settings(BLOCK)
    assert s["layer_height"] == "0.2"
    assert s["wall_loops"] == "3"
    assert s["sparse_infill_density"] == "15%"
    assert s["nozzle_temperature"] == "220"
    assert s["curr_bed_type"] == "Textured PEI Plate"
    assert s["bed_temperature"] == "55"
    assert s["print_settings_id"] == "0.20 Balanced – PrintEase"
    assert s["filament_settings_id"] == "Elegoo PLA @ECC2"
    assert "unrelated_key" not in s


def test_ignores_lines_outside_block():
    s = parse_settings("; layer_height = 0.28\n" + BLOCK)
    assert s["layer_height"] == "0.2"


def test_no_block_gives_empty():
    assert parse_settings("; HEADER_BLOCK_START\nG28\nG1 X10\n") == {}
