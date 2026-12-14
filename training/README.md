# Experimental ISL phrase training

This folder is independent of the extension's existing letter recognizer and audio captions.
It trains a small CPU PyTorch bidirectional GRU from MediaPipe hand/upper-body pose sequences.
Nothing is uploaded. Original dataset files are read-only.

## Run

Use a dedicated Python environment with `requirements.txt` when installing dependencies.
The initial local run used the already-installed Python 3.13 environment; no global packages
were changed. Run these commands from the extension repository:

```powershell
python training/extract.py "D:\Ctrl+ME\Phrases Training"
python training/train.py
python training/predict.py "PATH_TO_NEW_TRIMMED_VIDEO.mp4"
python -m unittest discover -s training/tests -v
```

Extraction downloads official versioned MediaPipe detector assets on first use, records
their SHA-256 hashes, and caches per-example landmark features. Video frames are sampled
at approximately 12.5 FPS (all frames decoded to check readability); ordered image sequences
use every image. Longest frame side is capped at 640 pixels without changing aspect ratio.
No horizontal flip is applied. Both training and prediction use the same preprocessing.
Do not point extraction at a different dataset without reviewing `labels.json`, still-only
class flags, image-sequence layout and cache provenance.

## Outputs

- `artifacts/manifest.json`: every input, type, content hashes and detection coverage.
- `artifacts/splits.json`: complete-example, duplicate-group-aware split; not signer-independent.
- `artifacts/evaluation_model.pt`: trained only on the training split; selected using validation loss.
- `artifacts/metrics.json`: held-out test metrics, per-class confusion, histories and versions.
- `artifacts/phrase_model.pt`: **separate refit on all supplied examples**, including test examples.
  It has no independent test score; never report its training accuracy as generalization.
- `TRAINING_REPORT.md`: generated human-readable results.

Artifacts, source videos and Python caches are not committed. Keep checkpoints with their
manifest/metrics/labels and detector files. Loading the checkpoint uses `weights_only=True`.

## Scope and limitations

The supplied folder contains 77 videos, 230 numbered frames in seven "Thank you so much"
sequences, and seven independent AGREE stills. All are accounted for. AGREE stills are
individually repeated to the required tensor length, **not** combined into a fictional video;
they provide no temporal evidence and AGREE is blocked in prediction. Confirm the numbered
image sequence ordering with the dataset owner.

Signer IDs are unavailable. Exact source/decoded duplicates are grouped across evaluation
splits, but near-duplicates and repeated signers may still make the result optimistic.
No fluent-signer label audit has been performed.

The prediction CLI outputs **candidates only**, never ready-to-display captions. Thresholds
(0.85 softmax, 0.25 margin) are heuristic, not calibrated. There is no background class,
reliable unknown-sign rejection, full facial-expression model, automatic phrase segmentation,
signer tracking, meeting-tab capture or extension integration. P008 means only the introduction
template; the model cannot infer the actual person's name. A proper live model needs more
data, verified signer-disjoint evaluation, rest/ordinary-motion negatives, and live testing.
