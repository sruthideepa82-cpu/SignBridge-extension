"""Inventory and extract every video, numbered frame sequence, and isolated still.

No source files are modified. All caches and detector models are local artifacts.
"""
import argparse
import hashlib
import json
import re
import urllib.request
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

from phrase_model import PREPROCESS_VERSION, make_features

HERE = Path(__file__).resolve().parent
VIDEOS = {".mp4", ".mov", ".avi", ".mkv"}
IMAGES = {".jpg", ".jpeg", ".png"}
MODEL_URLS = {
    "hand_landmarker.task": "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task",
    "pose_landmarker_lite.task": "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task",
}


def natural_key(path):
    return [int(s) if s.isdigit() else s.casefold() for s in re.split(r"(\d+)", path.name)]


def digest_files(files):
    digest = hashlib.sha256()
    for path in files:
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def discover(root, labels):
    examples, covered = [], set()
    for index, label in enumerate(labels):
        folder = root / label["folder"]
        if not folder.is_dir():
            raise ValueError(f"Missing phrase folder: {folder}")
        videos = sorted(p for p in folder.rglob("*") if p.suffix.lower() in VIDEOS)
        for path in videos:
            examples.append((index, "video", [path]))
            covered.add(path)
        # Each nested folder is one ordered image sequence. Root images are
        # independent stills: never join different people into a fake video.
        for directory in sorted({folder, *(p for p in folder.rglob("*") if p.is_dir())}):
            images = sorted((p for p in directory.iterdir() if p.suffix.lower() in IMAGES), key=natural_key)
            if not images:
                continue
            if directory == folder:
                examples.extend((index, "still", [path]) for path in images)
            else:
                examples.append((index, "image_sequence", images))
            covered.update(images)
    unknown = [str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and p not in covered]
    if unknown:
        raise ValueError(f"Unaccounted dataset files: {unknown}")
    if not examples:
        raise ValueError("No examples found")
    return examples


def ensure_models(directory):
    directory.mkdir(parents=True, exist_ok=True)
    for name, url in MODEL_URLS.items():
        path = directory / name
        if not path.exists():
            print(f"Downloading official detector: {name}", flush=True)
            temp = path.with_suffix(".download")
            urllib.request.urlretrieve(url, temp)
            temp.replace(path)
    return {name: hashlib.sha256((directory / name).read_bytes()).hexdigest() for name in MODEL_URLS}


class Extractor:
    def __init__(self, models):
        self.hand = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(models / "hand_landmarker.task")),
            running_mode=vision.RunningMode.IMAGE, num_hands=2,
            min_hand_detection_confidence=.35, min_hand_presence_confidence=.35))
        self.pose = vision.PoseLandmarker.create_from_options(vision.PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(models / "pose_landmarker_lite.task")),
            running_mode=vision.RunningMode.IMAGE, num_poses=1,
            min_pose_detection_confidence=.35, min_pose_presence_confidence=.35))

    def close(self):
        self.hand.close()
        self.pose.close()

    def frame(self, bgr):
        height, width = bgr.shape[:2]
        if max(height, width) > 640:
            bgr = cv2.resize(bgr, (round(width * 640 / max(height, width)), round(height * 640 / max(height, width))))
        rgb = np.ascontiguousarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        hr, pr = self.hand.detect(image), self.pose.detect(image)
        hands = np.zeros((2, 21, 3), dtype=np.float32)
        scores = [0., 0.]
        for points, handedness in zip(hr.hand_landmarks, hr.handedness):
            slot = 0 if handedness[0].category_name == "Left" else 1
            if handedness[0].score > scores[slot]:
                hands[slot] = [[p.x, p.y, p.z] for p in points]
                scores[slot] = handedness[0].score
        pose = np.zeros((33, 4), dtype=np.float32)
        if pr.pose_landmarks:
            pose[:] = [[p.x, p.y, p.z, p.visibility] for p in pr.pose_landmarks[0]]
        return hands, pose, width / height

    def example(self, kind, files):
        hands, poses, aspects = [], [], []
        decoded_hash = hashlib.sha256()
        def add(frame):
            decoded_hash.update(np.asarray(frame.shape, dtype=np.int32).tobytes())
            decoded_hash.update(frame.tobytes())
            h, p, a = self.frame(frame)
            hands.append(h)
            poses.append(p)
            aspects.append(a)
        if kind == "video":
            cap = cv2.VideoCapture(str(files[0]))
            expected = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            fps = cap.get(cv2.CAP_PROP_FPS)
            stride = max(1, round(fps / 12.5)) if fps > 0 else 2
            count = 0
            try:
                while True:
                    ok, frame = cap.read()
                    if not ok:
                        break
                    if count % stride == 0:
                        add(frame)
                    count += 1
            finally:
                cap.release()
            if count == 0 or (expected > 0 and count < expected - 1):
                raise ValueError(f"Incomplete/unreadable video: {files[0]} ({count}/{expected} frames)")
        else:
            for path in files:
                frame = cv2.imread(str(path))
                if frame is None:
                    raise ValueError(f"Unreadable image: {path}")
                add(frame)
        if not hands:
            raise ValueError(f"No decoded frames: {files}")
        if max(aspects) - min(aspects) > .01:
            raise ValueError(f"Inconsistent frame sizes: {files}")
        hands, poses = np.stack(hands), np.stack(poses)
        coverage = float(np.any(hands != 0, axis=(1, 2, 3)).mean())
        # Do not silently train on all-zero examples or silently omit supplied videos.
        if coverage == 0:
            raise ValueError(f"No hand detections: {files}")
        return make_features(hands, poses, aspects[0]), {
            "sampled_frames": len(hands), "hand_coverage": coverage,
            "pose_coverage": float((poses[:, 11, 3] > .5).mean()),
            "decoded_sha256": decoded_hash.hexdigest(),
        }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, default=HERE / "artifacts")
    args = parser.parse_args()
    labels = json.loads((HERE / "labels.json").read_text())
    examples = discover(args.root, labels)
    args.out.mkdir(parents=True, exist_ok=True)
    models, cache = args.out / "detectors", args.out / "features"
    cache.mkdir(exist_ok=True)
    model_hashes = ensure_models(models)
    extractor = Extractor(models)
    manifest = {"dataset_root": str(args.root.resolve()), "preprocess": PREPROCESS_VERSION,
                "detectors": model_hashes, "labels": labels, "examples": [],
                "limitations": ["No verified signer IDs: evaluation is NOT signer-independent.",
                                "P001 has still images only; not eligible for live prediction.",
                                "P010 image order inferred from numeric filenames; source FPS unknown.",
                                "No background/unknown class; no proven rejection of unsupported signs.",
                                "P008 cannot recognize or fill in a person's name."]}
    try:
        for number, (target, kind, files) in enumerate(examples, 1):
            source_hash = digest_files(files)
            key = hashlib.sha256((source_hash + PREPROCESS_VERSION + json.dumps(model_hashes, sort_keys=True)).encode()).hexdigest()
            path = cache / f"{key}.npz"
            if path.exists():
                with np.load(path, allow_pickle=False) as saved:
                    details = json.loads(str(saved["details"]))
            else:
                features, details = extractor.example(kind, files)
                np.savez_compressed(path, features=features, details=json.dumps(details))
            entry = {"label": target, "id": labels[target]["id"], "kind": kind,
                     "files": [str(p.relative_to(args.root)) for p in files],
                     "source_sha256": source_hash, "cache": path.name, **details}
            manifest["examples"].append(entry)
            print(f'[{number}/{len(examples)}] {entry["id"]} {kind}: {len(files)} files, hands {details["hand_coverage"]:.0%}', flush=True)
            (args.out / "manifest.partial.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    finally:
        extractor.close()
    manifest["source_file_count"] = sum(len(e["files"]) for e in manifest["examples"])
    manifest["video_count"] = sum(e["kind"] == "video" for e in manifest["examples"])
    manifest["complete"] = True
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f'Complete: {len(examples)} examples; {manifest["source_file_count"]} source files.', flush=True)


if __name__ == "__main__":
    main()
