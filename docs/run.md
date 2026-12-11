# The run

`run` takes a set of masters to a new folder that holds a candidate picture, the value
of every gate on it, a review sheet and a receipt.

```bash
astro-rsi run MASTERS --output NEW-FOLDER [--ranges my-ranges.json] [--loose-masters] [--channel FILE=TOKEN]
```

- `MASTERS` is the folder Ultra-Fast WBPP published. `--loose-masters` and `--channel`
  read masters from another stacker, as in `preflight`.
- `--output` is a folder that does not exist yet, in a folder that does. It may not
  lie inside `MASTERS`.
- `--ranges` is the file of ranges the author accepts, as in
  [`gates`](gates.md). Without it only the three universal ranges are judged.

A *candidate* is a picture the run proposes. A gate can veto it; only its author can
accept it.

## Stages

| Stage | What it does |
|---|---|
| masters | Reads the folder into a handoff and checks every master's SHA-256 against the engine's receipt. A mismatch ends the run. |
| conditions | Measures every channel: sky level and noise, stars, FWHM, saturation, sampling. |
| candidate | Forms the picture and writes `candidate.tif`. |
| gates | Reads `candidate.tif` back and measures it with every gate, judging each value against its range. |
| record | Writes `review.md`, then `receipt.json`. |
| publish | Renames the staging folder to the output folder. |

Everything before *candidate* writes nothing. From there the run writes into
`NEW-FOLDER.astro-rsi-staging`, beside the output, and the last stage renames that
folder into place with a rename that fails if the name was taken meanwhile. So the
output folder holds a whole, recorded run, or it does not exist:

- A run that is refused (the output or the staging folder exists, the channels form no
  picture) has written nothing.
- A run that fails or is interrupted after that removes its staging folder.
- A staging folder is left behind only when the process is killed. The next run for
  the same output refuses to start until it is removed.

### The candidate of this version

The candidate is a starting point, not a finished picture. No PixInsight process runs
yet.

- **Channels.** Red, green and blue masters give a colour picture. Without all three,
  the luminance master, or the only master there is, gives a grey one. Any other set
  (a narrowband set, for example) is refused in this version. Channels that were not
  used are still measured and listed.
- **Tone curve.** Each channel starts from its own sky: its shadows point lies below
  its sky level by six sigmas of the noisiest channel, so no channel's sky noise is
  clipped and every channel's sky lands on the same display level, 0.10. From there
  all channels share one midtones curve, with white at the largest value in the data.
  The sky is therefore neutral, and the channels keep their relative gains: colours
  are not calibrated.
- **Pixels without data.** A pixel that is not a number, or exactly zero, in any
  channel used (a mosaic's border) is written at the lowest 16-bit step above black.
  `valid.npy` marks where the data are, and the gates leave the rest out.

## Exit codes

`run` ends with one conclusion line and the exit code of the gates:

| Code | Meaning | Published |
|---|---|---|
| 0 | Every value that has a range was measured and lies inside it. | yes |
| 2 | At least one veto. | yes, with the veto on record |
| 3 | No veto, but a value that has a range could not be measured. | yes |
| 1 | The run failed. | no |
| 64 | The run was refused before anything was written. | no |

A candidate with a veto is published because its defects are the point of the record:
they are what the next render has to answer.

## The published folder

| File | What it is |
|---|---|
| `candidate.tif` | The candidate: 16-bit, RGB or grey, lossless. |
| `valid.npy` | Only when some pixels hold no data: a boolean array, true where the data are. Pass it to `gates --valid` to measure the candidate again. |
| `review.md` | For a person: the preflight report of the masters, how the candidate was formed, the gate table. |
| `receipt.json` | For a program: every number of the run. |

## The receipt

`receipt.json` is one JSON object in a canonical form: keys sorted, no spaces, ASCII,
one newline at the end. A number that could not be measured is `null`. Files are
recorded by name, never by path.

| Key | Holds |
|---|---|
| `format` | The receipt's format, `1`. |
| `receiptId` | `sha256:` and the SHA-256 of the receipt itself (see below). |
| `tool` | This project's name and version. |
| `software` | The versions of the libraries that touched the pixels. |
| `masters` | The folder's name, the engine's receipt id, whether the masters were verified against it, the target the engine recorded, and each master's channel, name, SHA-256 and size. |
| `conditions` | What was measured of every channel. |
| `candidate` | The file, the channels it was formed from and those not used, the tone curve, and the number of pixels without data. |
| `ranges` | The ranges the gates judged against. |
| `gates` | Every gate result: id, verdict, value, range, samples, detail, worst places. |
| `outputs` | Name, SHA-256 and size of every other file in the folder. |
| `seconds` | Wall time per stage. |

`receiptId` is computed over the canonical form of the receipt without `receiptId`
and without anything recorded under a key named `seconds`. Two runs of the same
masters by the same version therefore have the same id, and any change to a master, a
measured value or an output changes it.

## Verifying a folder

```bash
astro-rsi verify FOLDER
```

checks that `receipt.json` is in the canonical form and carries its own id, and that
the folder holds exactly the files the receipt records, each with the recorded size
and SHA-256. Files whose names start with a dot (a `.DS_Store`, for example) are not
part of a run and are ignored. The command exits 0 when everything matches and 1 with
the first difference named. The masters are not read: the receipt records their
hashes, the folder does not hold them.
