"""Local trimmed-clip inference. Always returns experimental candidates, not captions."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch

from extract import Extractor, IMAGES, VIDEOS, natural_key
from phrase_model import PREPROCESS_VERSION, PhraseGRU, resample

HERE = Path(__file__).resolve().parent


def classify(features, checkpoint):
    if checkpoint["preprocess"] != PREPROCESS_VERSION:
        raise ValueError("Incompatible model preprocessing")
    model = PhraseGRU(len(checkpoint["labels"]))
    model.load_state_dict(checkpoint["state_dict"])
    model.eval()
    x = torch.from_numpy(resample(features))
    x = (x - checkpoint["mean"]) / checkpoint["std"]
    with torch.no_grad():
        scores = model(x.unsqueeze(0)).softmax(-1)[0].numpy()
    order = np.argsort(scores)[::-1]
    candidates = [{
        "id": checkpoint["labels"][i]["id"],
        "phrase": checkpoint["labels"][i].get("caption", checkpoint["labels"][i]["phrase"]),
        "score": float(scores[i]),
    } for i in order[:3]]
    label = checkpoint["labels"][order[0]]
    if label.get("static_only"):
        status = "blocked_static_only_class"
    elif scores[order[0]] < .85 or scores[order[0]] - scores[order[1]] < .25:
        status = "uncertain"
    else:
        status = "experimental_candidate_not_verified"
    return {
        "status": status, "caption": None, "candidates": candidates,
        "warning": "Not live-ready. Scores are uncalibrated; unsupported signs may score highly. No background class or continuous-sign segmentation.",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path, help="One trimmed video, still, or numbered frame directory")
    parser.add_argument("--artifacts", type=Path, default=HERE / "artifacts")
    args = parser.parse_args()
    torch.set_num_threads(4)
    if not args.source.exists():
        raise FileNotFoundError(args.source)
    if args.source.is_dir():
        files = sorted((p for p in args.source.iterdir() if p.suffix.lower() in IMAGES), key=natural_key)
        kind = "image_sequence"
    elif args.source.suffix.lower() in VIDEOS:
        kind, files = "video", [args.source]
    elif args.source.suffix.lower() in IMAGES:
        kind, files = "still", [args.source]
    else:
        raise ValueError("Unsupported source format")
    if not files:
        raise ValueError("No images in sequence directory")
    checkpoint = torch.load(args.artifacts / "phrase_model.pt", map_location="cpu", weights_only=True)
    for name, expected in checkpoint["detector_sha256"].items():
        actual = hashlib.sha256((args.artifacts / "detectors" / name).read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Detector does not match training: {name}")
    extractor = Extractor(args.artifacts / "detectors")
    try:
        features, details = extractor.example(kind, files)
    finally:
        extractor.close()
    result = classify(features, checkpoint)
    if kind == "still":
        result["status"] = "still_image_not_temporal_evidence"
    result["detection"] = details
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
