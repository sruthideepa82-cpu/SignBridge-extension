# ISL phrase training result

Generated: 2026-12-14T09:42:37.270975+00:00.

## Result

- Final checkpoint: `training/artifacts/phrase_model.pt` (CPU PyTorch bidirectional GRU).
- All **77 videos** and all **237 images** used in the final refit: **91 examples**, **13 labels**.
- Selected training duration: **19 epochs**. Seed: `20261214`.
- Separate held-out evaluation model: **46.2% accuracy**, **0.372 macro F1**, on **13 examples**.
- Split: {'train': 65, 'validation': 13, 'test': 13}. Exact source/decoded duplicate groups: 0.
- Evaluation is **NOT signer-independent**. Signer IDs are not provided; the same people may occur in different splits. Near-duplicate recordings are not automatically detected.
- This test score belongs to `evaluation_model.pt`, **not** the final all-data refit.

| ID | Phrase | Videos | Ordered image sequences | Stills | Held-out recall |
|---|---|---:|---:|---:|---:|
| P001 | AGREE | 0 | 0 | 7 | 0% (1 test) |
| P002 | Can you repeat that please | 7 | 0 | 0 | 0% (1 test) |
| P003 | Congratulations | 7 | 0 | 0 | 100% (1 test) |
| P004 | Do not worry | 7 | 0 | 0 | 0% (1 test) |
| P005 | Hi, how are you | 7 | 0 | 0 | 0% (1 test) |
| P006 | How old are you | 7 | 0 | 0 | 0% (1 test) |
| P007 | I am really grateful | 7 | 0 | 0 | 0% (1 test) |
| P008 | My name is XXXXXXXX | 7 | 0 | 0 | 100% (1 test) |
| P009 | Nice to meet you | 7 | 0 | 0 | 0% (1 test) |
| P010 | Thank you so much | 0 | 7 | 0 | 100% (1 test) |
| P011 | You are good | 7 | 0 | 0 | 100% (1 test) |
| P012 | You are welcome | 7 | 0 | 0 | 100% (1 test) |
| P013 | You can do it | 7 | 0 | 0 | 100% (1 test) |

## Important limitations

- No verified signer IDs: evaluation is NOT signer-independent.
- P001 has still images only; not eligible for live prediction.
- P010 image order inferred from numeric filenames; source FPS unknown.
- No background/unknown class; no proven rejection of unsupported signs.
- P008 cannot recognize or fill in a person's name.
- P001 stills are independent examples, repeated in time only for tensor compatibility. They do not teach motion. P001 is blocked by the prediction CLI.
- P010 numbered frame ordering is an assumption requiring dataset-owner confirmation.
- 5 examples have hands detected in fewer than half of sampled frames; see `metrics.json` for the list. These were retained to use all supplied material.
- The model expects **one trimmed phrase clip** and one visible signer. It does not segment continuous signing.
- Softmax scores are uncalibrated; no threshold guarantees correct captions.
- Hand and upper-body pose features include only sparse facial anchors, not full facial expressions.
- Dataset labels are trusted as supplied; signing correctness and permission to use the data require owner/fluent-signer verification.
- No extension/backend inference changes were made; this is offline training, not working meeting translation.

## Reproduce

From the extension repository, using the Python environment described in `training/requirements.txt`:

```powershell
python training/extract.py "D:\Ctrl+ME\Phrases Training"
python training/train.py
python training/predict.py "PATH_TO_A_NEW_TRIMMED_VIDEO.mp4"
python -m unittest discover -s training/tests -v
```

Detailed per-example provenance, detector hashes, splits, confusion matrix, versions and histories are in `training/artifacts/`.
Checkpoint SHA-256: `df870c3ddab4b83e0028b3e65b94374679b9be5820daceaf43a469e51520ad4e`.
