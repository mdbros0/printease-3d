from printhub.api.slices import printer_name


def test_the_printer_file_name_is_plain_ascii():
    # the printer's upload header takes latin-1 only: "– combined" made Send and print fail with HTTP 500
    name = printer_name("0.16mm layer 2 walls 10% infill – combined", 1, "abcdef123")
    assert name == "0.16mm layer 2 walls 10% infill - combined p1 abcdef.gcode"
    assert printer_name("Café “Bust”", 2, "x" * 9) == "Cafe Bust p2 xxxxxx.gcode"
    assert printer_name("頭", 1, "abcdef") == "model p1 abcdef.gcode"
    name.encode("latin-1")
