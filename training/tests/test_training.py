import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from extract import discover, natural_key
from phrase_model import FEATURE_DIM, PhraseGRU, make_features, resample
from predict import classify
from train import split_sources


class TrainingTests(unittest.TestCase):
    def test_numeric_order(self):
        paths = [Path(f"frame ({i}).jpg") for i in (10, 1, 2)]
        self.assertEqual([p.name for p in sorted(paths, key=natural_key)],
                         ["frame (1).jpg", "frame (2).jpg", "frame (10).jpg"])

    def test_discovery_never_joins_root_stills(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "phrase" / "1").mkdir(parents=True)
            for name in ["a.jpg", "b.jpg", "clip.MP4", "1/frame (1).jpg", "1/frame (2).jpg"]:
                (root / "phrase" / name).touch()
            examples = discover(root, [{"folder": "phrase"}])
            self.assertEqual(sorted(kind for _, kind, _ in examples),
                             ["image_sequence", "still", "still", "video"])

    def test_shapes_missing_detections_and_static_repeat(self):
        features = make_features(np.zeros((1, 2, 21, 3)), np.zeros((1, 33, 4)), 1.5)
        self.assertEqual(features.shape, (1, FEATURE_DIM))
        self.assertTrue(np.isfinite(features).all())
        self.assertTrue((features == 0).all())
        self.assertEqual(resample(features).shape, (48, FEATURE_DIM))
        with self.assertRaises(ValueError):
            resample(np.zeros((0, FEATURE_DIM)))

    def test_model_forward(self):
        model = PhraseGRU().eval()
        with torch.no_grad():
            output = model(torch.zeros(2, 48, FEATURE_DIM))
        self.assertEqual(tuple(output.shape), (2, 13))
        self.assertTrue(torch.isfinite(output).all())

    def test_body_coordinate_translation_invariance(self):
        hands = np.ones((3, 2, 21, 3), dtype=np.float32) * .2
        hands[:, :, 9, :2] += .05
        pose = np.ones((3, 33, 4), dtype=np.float32)
        pose[..., :3] = .4
        pose[:, 11, 0] = .3
        pose[:, 12, 0] = .6
        original = make_features(hands, pose, 1.5)
        hands[..., :2] += .1
        pose[..., :2] += .1
        shifted = make_features(hands, pose, 1.5)
        np.testing.assert_allclose(original, shifted, atol=1e-5)

    def test_train_normalization_ignores_holdout(self):
        from train import normalization
        sequences = [np.ones((3, FEATURE_DIM), dtype=np.float32),
                     np.full((3, FEATURE_DIM), 1000, dtype=np.float32)]
        mean, std = normalization(sequences, [0])
        np.testing.assert_array_equal(mean, np.ones(FEATURE_DIM))
        np.testing.assert_allclose(std, .1)

    def test_no_duplicate_leakage(self):
        examples = [{"label": label, "source_sha256": f"{label}-{i}",
                     "decoded_sha256": f"{label}-{i}"} for label in range(2) for i in range(4)]
        examples.append(dict(examples[0]))
        splits, duplicates = split_sources(examples, 2)
        self.assertEqual(duplicates, [[0, 8]])
        self.assertEqual(sorted(sum(splits.values(), [])), list(range(9)))
        owners = {i: name for name, indices in splits.items() for i in indices}
        self.assertEqual(owners[0], owners[8])

    def test_conflicting_duplicate_labels_fail(self):
        with self.assertRaises(ValueError):
            split_sources([{"label": i, "source_sha256": "same", "decoded_sha256": "same"} for i in (0, 1)], 2)

    def test_prediction_blocks_static_label_and_no_caption(self):
        from phrase_model import PREPROCESS_VERSION
        model = PhraseGRU()
        for param in model.parameters():
            param.data.zero_()
        model.head[-1].bias.data[0] = 20
        checkpoint = {"state_dict": model.state_dict(), "mean": torch.zeros(FEATURE_DIM),
                      "std": torch.ones(FEATURE_DIM), "preprocess": PREPROCESS_VERSION,
                      "labels": [{"id": f"P{i+1:03d}", "phrase": str(i), "static_only": i == 0} for i in range(13)]}
        result = classify(np.zeros((4, FEATURE_DIM), dtype=np.float32), checkpoint)
        self.assertEqual(result["status"], "blocked_static_only_class")
        self.assertIsNone(result["caption"])


if __name__ == "__main__":
    unittest.main()
