# Sample images

Test images for the vision smoke test and the pipeline tests. They are **not**
training data and must never be enrolled in the real gallery.

| File | Source | Licence |
|---|---|---|
| `face.jpg` | Official portrait of President Barack Obama, Wikimedia Commons (`President_Barack_Obama.jpg`) | Public domain (work of the US federal government) |
| `gate-frame-transformed.jpg` | `face.jpg` rotated -7 deg, scaled 0.85, re-encoded at JPEG quality 72 | derived, same licence |
| `no-face.jpg` | synthetic 1280x720 frame with a grey rectangle | generated, none needed |

The two derived frames reproduce the two gate situations that matter: the same person from a
different angle and a worse camera (`allow`, cosine 0.98 against the enrolled copy), and a frame
with nobody in it (`422 no_face`, no decision at all).

Why a public-domain portrait rather than a campus photo: the pipeline must be
testable by anyone who clones the repository, without handling real student
biometrics outside the consent workflow. Real evaluation runs on the consented
campus dataset with the identity-disjoint split from the architecture document.

Usage:

```bash
python -m vision.smoke samples/face.jpg
```

A second image may be added for the similarity check; any public-domain portrait
works and the licence should be recorded in this table.

Regenerate the derived fixtures with `python samples/make_fixtures.py`.
