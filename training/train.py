"""Evaluate on held-out source groups, then refit a separate model on ALL examples."""
import argparse
import copy
import hashlib
import importlib.metadata
import json
import platform
import random
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score

from phrase_model import FEATURE_DIM, PREPROCESS_VERSION, SEQUENCE_LENGTH, PhraseGRU, resample

HERE = Path(__file__).resolve().parent
SEED = 20261214


def seed_all(seed):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.set_num_threads(4)
    torch.use_deterministic_algorithms(True)


def split_sources(examples, classes):
    """Group identical source OR decoded content; never randomly split frames."""
    parent = list(range(len(examples)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    seen = {}
    for i, example in enumerate(examples):
        for field in ("source_sha256", "decoded_sha256"):
            key = (field, example[field])
            if key in seen:
                parent[find(i)] = find(seen[key])
            seen[key] = i
    groups = defaultdict(list)
    for i in range(len(examples)):
        groups[find(i)].append(i)
    by_label = defaultdict(list)
    for indices in groups.values():
        targets = {examples[i]["label"] for i in indices}
        if len(targets) != 1:
            raise ValueError(f"Identical content has conflicting labels: {indices}")
        by_label[targets.pop()].append(indices)
    rng = np.random.default_rng(SEED)
    splits = {"train": [], "validation": [], "test": []}
    for label in range(classes):
        items = by_label[label]
        if len(items) < 3:
            raise ValueError(f"Class {label} needs >=3 distinct examples for train/validation/test")
        rng.shuffle(items)
        splits["test"].extend(items[0])
        splits["validation"].extend(items[1])
        splits["train"].extend(i for group in items[2:] for i in group)
    duplicates = [indices for indices in groups.values() if len(indices) > 1]
    return {name: sorted(indices) for name, indices in splits.items()}, duplicates


def normalization(sequences, indices):
    frames = np.concatenate([sequences[i] for i in indices])
    return frames.mean(axis=0).astype(np.float32), frames.std(axis=0).clip(.1).astype(np.float32)


def prepare_batch(sequences, indices, mean, std, augment, rng):
    arrays = []
    for i in indices:
        sequence = sequences[i]
        if augment and len(sequence) > 1:
            # Small temporal crop/speed variation, no mirroring or sign reversal.
            start = rng.uniform(0, .08) * (len(sequence) - 1)
            end = rng.uniform(.92, 1) * (len(sequence) - 1)
            sample = resample(sequence, positions=np.linspace(start, end, SEQUENCE_LENGTH))
        else:
            sample = resample(sequence)
        sample = (sample - mean) / std
        if augment:
            sample += rng.normal(0, .015, sample.shape).astype(np.float32)
        arrays.append(sample)
    return torch.from_numpy(np.stack(arrays))


def predict(model, sequences, indices, mean, std):
    model.eval()
    with torch.no_grad():
        return model(prepare_batch(sequences, indices, mean, std, False, None)).softmax(dim=-1).numpy()


def fit(sequences, targets, indices, classes, epochs, validation=None):
    seed_all(SEED)
    rng = np.random.default_rng(SEED)
    mean, std = normalization(sequences, indices)
    model = PhraseGRU(classes)
    optimizer = torch.optim.AdamW(model.parameters(), lr=.001, weight_decay=.01)
    loss_fn = torch.nn.CrossEntropyLoss(label_smoothing=.05)
    best, best_loss, best_epoch, stale = None, float("inf"), 0, 0
    history = []
    for epoch in range(1, epochs + 1):
        model.train()
        order = rng.permutation(indices)
        loss_sum = 0.
        for start in range(0, len(order), 16):
            batch = order[start:start + 16]
            x = prepare_batch(sequences, batch, mean, std, True, rng)
            y = torch.tensor(targets[batch], dtype=torch.long)
            optimizer.zero_grad()
            loss = loss_fn(model(x), y)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.)
            optimizer.step()
            loss_sum += float(loss.detach()) * len(batch)
        row = {"epoch": epoch, "training_loss": loss_sum / len(indices)}
        if validation is not None:
            probabilities = predict(model, sequences, validation, mean, std)
            val_loss = float(-np.log(probabilities[np.arange(len(validation)), targets[validation]].clip(1e-8)).mean())
            row.update(validation_loss=val_loss,
                       validation_accuracy=float((probabilities.argmax(1) == targets[validation]).mean()))
            if val_loss < best_loss - .0001:
                best_loss, best_epoch, stale = val_loss, epoch, 0
                best = copy.deepcopy(model.state_dict())
            else:
                stale += 1
        history.append(row)
        if epoch == 1 or epoch % 10 == 0:
            print(json.dumps(row), flush=True)
        if validation is not None and stale >= 30:
            break
    if validation is not None:
        model.load_state_dict(best)
    else:
        best_epoch = epochs
    return model, mean, std, best_epoch, history


def save_model(path, model, mean, std, labels, purpose, epochs, manifest_sha, detector_hashes):
    torch.save({
        "state_dict": model.state_dict(), "mean": torch.from_numpy(mean),
        "std": torch.from_numpy(std), "labels": labels, "feature_dim": FEATURE_DIM,
        "sequence_length": SEQUENCE_LENGTH, "preprocess": PREPROCESS_VERSION,
        "purpose": purpose, "epochs": epochs, "manifest_sha256": manifest_sha,
        "seed": SEED, "live_ready": False, "background_class": False,
        "detector_sha256": detector_hashes,
    }, path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifacts", type=Path, default=HERE / "artifacts")
    parser.add_argument("--epochs", type=int, default=180)
    parser.add_argument("--resume-refit", action="store_true",
                        help="Reuse completed held-out evaluation checkpoint; refit all data")
    args = parser.parse_args()
    if args.epochs < 1:
        raise ValueError("--epochs must be positive")
    manifest_path = args.artifacts / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not manifest.get("complete") or manifest["preprocess"] != PREPROCESS_VERSION:
        raise ValueError("Complete compatible extraction is required")
    examples, labels = manifest["examples"], manifest["labels"]
    sequences = []
    for entry in examples:
        with np.load(args.artifacts / "features" / entry["cache"], allow_pickle=False) as cached:
            features = cached["features"].copy()
        if not np.isfinite(features).all() or features.shape[1] != FEATURE_DIM:
            raise ValueError(f"Invalid features: {entry['cache']}")
        sequences.append(features)
    targets = np.array([entry["label"] for entry in examples])
    splits, duplicates = split_sources(examples, len(labels))
    (args.artifacts / "splits.json").write_text(json.dumps(splits, indent=2))
    print("Evaluation split sizes:", {key: len(value) for key, value in splits.items()}, flush=True)
    if args.resume_refit:
        checkpoint = torch.load(args.artifacts / "evaluation_model.pt", map_location="cpu", weights_only=True)
        if checkpoint["manifest_sha256"] != hashlib.sha256(manifest_path.read_bytes()).hexdigest():
            raise ValueError("Evaluation checkpoint belongs to a different dataset manifest")
        seed_all(SEED)
        model = PhraseGRU(len(labels))
        model.load_state_dict(checkpoint["state_dict"])
        mean, std = checkpoint["mean"].numpy(), checkpoint["std"].numpy()
        epochs, history = checkpoint["epochs"], []
    else:
        model, mean, std, epochs, history = fit(
            sequences, targets, splits["train"], len(labels), args.epochs, splits["validation"])
        (args.artifacts / "evaluation_history.json").write_text(json.dumps(history, indent=2))
    if not history and (args.artifacts / "evaluation_history.json").exists():
        history = json.loads((args.artifacts / "evaluation_history.json").read_text())
    probabilities = predict(model, sequences, splits["test"], mean, std)
    truth, predicted = targets[splits["test"]], probabilities.argmax(1)
    ids = [label["id"] for label in labels]
    manifest_sha = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    save_model(args.artifacts / "evaluation_model.pt", model, mean, std, labels,
               "Held-out evaluation; NOT trained on validation/test examples", epochs, manifest_sha, manifest["detectors"])
    report = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "seed": SEED, "selected_epochs": epochs, "evaluation": "source-group-held-out; NOT signer-independent",
        "test_accuracy": float(accuracy_score(truth, predicted)),
        "test_macro_f1": float(f1_score(truth, predicted, labels=list(range(len(labels))), average="macro", zero_division=0)),
        "classification_report": classification_report(truth, predicted, labels=list(range(len(labels))), target_names=ids, output_dict=True, zero_division=0),
        "confusion_matrix": confusion_matrix(truth, predicted, labels=list(range(len(labels)))).tolist(),
        "split_sizes": {key: len(value) for key, value in splits.items()},
        "duplicate_groups": duplicates, "labels": labels, "history": history,
        "test_predictions": [{"example": i, "files": examples[i]["files"],
                              "expected": ids[int(t)], "predicted": ids[int(p)],
                              "softmax_score": float(scores[p])}
                             for i, t, p, scores in zip(splits["test"], truth, predicted, probabilities)],
        "limitations": manifest["limitations"],
        "environment": {"python": platform.python_version(), "platform": platform.platform(),
                        **{name: importlib.metadata.version(name) for name in ["numpy", "torch", "mediapipe", "opencv-contrib-python", "scikit-learn"]}},
        "manifest_sha256": manifest_sha,
        "low_hand_coverage_examples": [
            {"files": entry["files"], "coverage": entry["hand_coverage"]}
            for entry in examples if entry["hand_coverage"] < .5],
    }
    print(f'Held-out accuracy: {report["test_accuracy"]:.1%}; macro F1: {report["test_macro_f1"]:.3f}', flush=True)
    # Persist evaluation before starting the independent, potentially long refit.
    (args.artifacts / "evaluation_metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Refitting a NEW model on ALL {len(examples)} examples for {epochs} epochs.", flush=True)
    final_model, final_mean, final_std, _, final_history = fit(
        sequences, targets, list(range(len(examples))), len(labels), epochs)
    final_path = args.artifacts / "phrase_model.pt"
    save_model(final_path, final_model, final_mean, final_std, labels,
               "Refit on ALL supplied examples; has NO independent test score", epochs, manifest_sha, manifest["detectors"])
    final_prob = predict(final_model, sequences, list(range(len(examples))), final_mean, final_std)
    report["final_refit"] = {
        "examples_used": len(examples), "source_files_used": manifest["source_file_count"],
        "videos_used": manifest["video_count"], "epochs": epochs,
        "training_accuracy_NOT_test_accuracy": float((final_prob.argmax(1) == targets).mean()),
        "checkpoint_sha256": hashlib.sha256(final_path.read_bytes()).hexdigest(),
        "history": final_history,
    }
    (args.artifacts / "metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    rows = []
    for i, label in enumerate(labels):
        entries = [e for e in examples if e["label"] == i]
        counts = {kind: sum(e["kind"] == kind for e in entries) for kind in ("video", "image_sequence", "still")}
        score = report["classification_report"][label["id"]]
        rows.append(f'| {label["id"]} | {label["phrase"]} | {counts["video"]} | {counts["image_sequence"]} | {counts["still"]} | {score["recall"]:.0%} ({int(score["support"])} test) |')
    text = f"""# ISL phrase training result

Generated: {report["created_utc"]}.

## Result

- Final checkpoint: `training/artifacts/phrase_model.pt` (CPU PyTorch bidirectional GRU).
- All **{manifest["video_count"]} videos** and all **{manifest["source_file_count"] - manifest["video_count"]} images** used in the final refit: **{len(examples)} examples**, **{len(labels)} labels**.
- Selected training duration: **{epochs} epochs**. Seed: `{SEED}`.
- Separate held-out evaluation model: **{report["test_accuracy"]:.1%} accuracy**, **{report["test_macro_f1"]:.3f} macro F1**, on **{len(truth)} examples**.
- Split: {report["split_sizes"]}. Exact source/decoded duplicate groups: {len(duplicates)}.
- Evaluation is **NOT signer-independent**. Signer IDs are not provided; the same people may occur in different splits. Near-duplicate recordings are not automatically detected.
- This test score belongs to `evaluation_model.pt`, **not** the final all-data refit.

| ID | Phrase | Videos | Ordered image sequences | Stills | Held-out recall |
|---|---|---:|---:|---:|---:|
{chr(10).join(rows)}

## Important limitations

{chr(10).join("- " + item for item in manifest["limitations"])}
- P001 stills are independent examples, repeated in time only for tensor compatibility. They do not teach motion. P001 is blocked by the prediction CLI.
- P010 numbered frame ordering is an assumption requiring dataset-owner confirmation.
- {len(report["low_hand_coverage_examples"])} examples have hands detected in fewer than half of sampled frames; see `metrics.json` for the list. These were retained to use all supplied material.
- The model expects **one trimmed phrase clip** and one visible signer. It does not segment continuous signing.
- Softmax scores are uncalibrated; no threshold guarantees correct captions.
- Hand and upper-body pose features include only sparse facial anchors, not full facial expressions.
- Dataset labels are trusted as supplied; signing correctness and permission to use the data require owner/fluent-signer verification.
- No extension/backend inference changes were made; this is offline training, not working meeting translation.

## Reproduce

From the extension repository, using the Python environment described in `training/requirements.txt`:

```powershell
python training/extract.py "D:\\Ctrl+ME\\Phrases Training"
python training/train.py
python training/predict.py "PATH_TO_A_NEW_TRIMMED_VIDEO.mp4"
python -m unittest discover -s training/tests -v
```

Detailed per-example provenance, detector hashes, splits, confusion matrix, versions and histories are in `training/artifacts/`.
Checkpoint SHA-256: `{report["final_refit"]["checkpoint_sha256"]}`.
"""
    (HERE / "TRAINING_REPORT.md").write_text(text, encoding="utf-8")
    print(f"Saved {final_path}; report: training/TRAINING_REPORT.md", flush=True)


if __name__ == "__main__":
    main()
