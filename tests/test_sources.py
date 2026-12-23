from spyderweb.sources.devices import CameraDevice, built_in_camera_index


def test_built_in_camera_is_preferred_over_virtual_index_zero():
    devices = [CameraDevice(0, "OBS Virtual Camera"), CameraDevice(1, "FaceTime HD Camera")]
    assert built_in_camera_index(devices) == 1


def test_first_real_camera_when_no_built_in_name():
    devices = [CameraDevice(0, "Zoom Virtual Camera"), CameraDevice(1, "USB Webcam")]
    assert built_in_camera_index(devices) == 1
    assert built_in_camera_index([]) == 0
