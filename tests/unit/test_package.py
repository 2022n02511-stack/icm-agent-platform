import icm_platform


def test_package_is_importable() -> None:
    assert icm_platform.__file__ is not None
