"""Shared sequence preprocessing and small temporal classifier; no browser changes."""
import numpy as np
import torch
from torch import nn

SEQUENCE_LENGTH = 48
# Nose, eye/ear anchors, mouth corners, shoulders, elbows, wrists, hips.
POSE_POINTS = [0, 2, 5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 23, 24]
FEATURE_DIM = 314
PREPROCESS_VERSION = "isl-body-hands-v1"


def make_features(hands, pose, aspect):
    """Unmirrored coordinates; stable handedness slots Left, Right.

    hands: T,2,21,3; pose: T,33,4 (xyz, visibility).
    Normalize position by shoulder center/width in aspect-corrected image units.
    Missing detections stay zero; presence/visibility explicitly accompany them.
    """
    hands = np.asarray(hands, dtype=np.float32).copy()
    pose = np.asarray(pose, dtype=np.float32).copy()
    if not len(hands) or len(hands) != len(pose):
        raise ValueError("Nonempty matching hand and pose sequences required")
    present = np.any(hands != 0, axis=(2, 3))
    hands[..., 0] *= aspect
    hands[..., 2] *= aspect
    pose[..., 0] *= aspect
    pose[..., 2] *= aspect
    valid = (pose[:, 11, 3] > .5) & (pose[:, 12, 3] > .5)
    centers = (pose[:, 11, :2] + pose[:, 12, :2]) / 2
    widths = np.linalg.norm(pose[:, 11, :2] - pose[:, 12, :2], axis=-1)
    valid &= widths > .025
    if valid.any():
        # Interpolate only within this clip; never across examples or splits.
        for dim in range(2):
            centers[:, dim] = np.interp(np.arange(len(pose)), np.flatnonzero(valid), centers[valid, dim])
        widths = np.interp(np.arange(len(pose)), np.flatnonzero(valid), widths[valid])
    else:
        centers[:] = [aspect / 2, .5]
        widths[:] = .3
    body_hands = hands.copy()
    body_hands[..., :2] -= centers[:, None, None, :]
    body_hands /= widths[:, None, None, None]
    body_hands *= present[..., None, None]
    local = hands - hands[:, :, :1, :]
    scale = np.linalg.norm(local[:, :, 9, :], axis=-1).clip(.01)
    local /= scale[:, :, None, None]
    local *= present[..., None, None]
    selected = pose[:, POSE_POINTS].copy()
    selected[..., :2] -= centers[:, None, :]
    selected[..., :3] /= widths[:, None, None]
    selected[selected[..., 3] < .3] = 0
    out = np.concatenate([
        body_hands.reshape(len(hands), -1),
        local.reshape(len(hands), -1),
        present.astype(np.float32),
        selected.reshape(len(hands), -1),
    ], axis=-1)
    return np.clip(np.nan_to_num(out), -10, 10).astype(np.float32)


def resample(sequence, length=SEQUENCE_LENGTH, positions=None):
    if len(sequence) == 0:
        raise ValueError("Cannot resample an empty sequence")
    if positions is None:
        positions = np.linspace(0, len(sequence) - 1, length)
    return np.stack([
        np.interp(positions, np.arange(len(sequence)), sequence[:, j])
        for j in range(sequence.shape[1])
    ], axis=1).astype(np.float32)


class PhraseGRU(nn.Module):
    def __init__(self, classes=13):
        super().__init__()
        self.project = nn.Sequential(nn.Linear(FEATURE_DIM, 64), nn.LayerNorm(64), nn.GELU())
        self.gru = nn.GRU(64, 64, batch_first=True, bidirectional=True)
        self.head = nn.Sequential(nn.Dropout(.35), nn.Linear(256, classes))

    def forward(self, x):
        x, _ = self.gru(self.project(x))
        return self.head(torch.cat([x.mean(dim=1), x.amax(dim=1)], dim=-1))
