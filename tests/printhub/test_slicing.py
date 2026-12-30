

def test_plate_type_defaults_to_textured_and_validates():
    from printhub.library.slicing import PLATE_TYPES, SliceRequest
    base = {"plate": 1, "process": "P", "slots": {}}
    assert SliceRequest.from_json(base).plate_type == "textured"
    assert SliceRequest.from_json({**base, "plate_type": "smooth"}).plate_type == "smooth"
    assert PLATE_TYPES["smooth"] == "High Temp Plate"
    import pytest
    with pytest.raises(ValueError):
        SliceRequest.from_json({**base, "plate_type": "glass"})
