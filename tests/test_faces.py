import numpy as np

from peephole.media import faces


def test_blank_is_no_face(tmp_path):
    assert faces.FaceBook(tmp_path).tag(np.zeros((240, 320, 3), np.uint8)) == "no face"


def test_train_empty_writes_nothing(tmp_path):
    assert faces.FaceBook(tmp_path).train() == 0
    assert not (tmp_path / "lbph.yml").exists()
