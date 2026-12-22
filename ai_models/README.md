# AI weather models for Odisha

This folder adds open AI weather models (NVIDIA FourCastNet 3, ECMWF AIFS, FuXi, Google GraphCast,
Google NeuralGCM) as extra **members** of the Odisha forecast. The correction U-Net and the final
blend later learn how much to trust each member for Odisha.

## Licences (checked 2026-12-20 on the official pages)

| Model | Weights licence | Commercial use | Code licence | Credit to show |
|---|---|---|---|---|
| ECMWF AIFS Single 1.0 | CC BY 4.0 | yes | Apache 2.0 (notebooks/scripts) | "ECMWF AIFS (CC BY 4.0)"; cite Lang et al. 2024 |
| NVIDIA FourCastNet 3 | Apache 2.0 | yes | Apache 2.0 (makani) | "NVIDIA FourCastNet 3 (Apache 2.0)" |
| FuXi-2.1 | CC BY 4.0 | yes | none stated | "FuXi (CC BY 4.0)"; cite Chen et al. 2023 |
| FuXi-1.0 (old ONNX) | not stated (Zenodo, not checked) | unknown, **do not use** | none stated | — |
| Google GraphCast / GenCast | updated Aug 2026 to allow commercial use (README) | yes, per the Aug 2026 update | Apache 2.0 | cite Lam et al. 2023 / Price et al. 2024; "Modified Copernicus Climate Change Service information" |
| Google NeuralGCM | CC BY-SA 4.0 | yes (share-alike applies to modified weights) | Apache 2.0 | cite Kochkov et al. 2024 |
| Huawei Pangu-Weather | BY-NC-SA 4.0, "commercial use forbidden" | **no** | none stated | research only; **not used on the website** |

If the OdishaWeatherman site earns money (ads, paid services), keep Pangu-Weather out completely.

## What runs where

This PC **cannot run any neural network**. Windows Smart App Control blocks the PyTorch library
(checked 2026-12-20), and there is no NVIDIA GPU. Every AI model therefore runs on a free
Google Colab or Kaggle GPU, started by you. Results come back as small NetCDF files that the
Odisha pipeline reads.

| Step in the plan | Where | Cost | Status |
|---|---|---|---|
| 1. Data and baselines (Open-Meteo forecasts, IMD truth) | this PC | Open-Meteo plan | waiting for `OPENMETEO_API_KEY` |
| 2. AI members as inference only, plus blend | Colab/Kaggle free GPU | free | script ready, **not yet run** |
| 3–5. Fine-tune FourCastNet 3 / GraphCast / NeuralGCM | rented A100/H100 | paid: needs your budget | not started |
| 6. GenCast / CorrDiff probabilities | Colab, then rented GPU | free, then paid | not started |
| 7. Final test (sealed test period) | this PC | free | at the end |

### Why step 2 comes before any fine-tuning

- The archived forecasts we can download start in 2024, so the blend can only be trained on
  2024–2026. Fine-tuning a global model on 1990–2019 ERA5 needs tens of terabytes of data and
  many GPU-days. That only pays off if the blend shows the member is worth it for Odisha.
- ECMWF AIFS (an AI model) already comes archived from Open-Meteo from 2025-02-18. It is in
  `config.yaml` as the 6th model, at no GPU cost.

## Step 2: run the AI members on Colab

1. Open https://colab.research.google.com, choose **Runtime → Change runtime type → T4 GPU**.
2. Upload `colab_members.py`, or copy it into a cell, and run it.
3. It asks for your Google Drive, then writes `odisha_ai_members/<model>/<init>.nc` there.
   Each file holds the context box 5–35°N, 70–100°E, every 6 h out to 168 h.
4. It can be stopped and restarted: files that already exist are skipped.
5. Download the folder into `data/store/ai_members/`. A later script adds the files to the blend.

Notes:
- **Starting data.** Past dates start from ERA5 (Google's public copy, free). Today's run starts
  from the NOAA GFS analysis, or from the ECMWF IFS open-data analysis when the model accepts it.
- **Time.** Expect a few minutes per model per start date on a T4. Free Colab sessions stop after
  some hours, so run in batches.
- **Memory.** Some models may need more memory than a free T4 has; the script then skips that
  model and says so. GraphCast 0.25° and AIFS are the most likely to need a bigger GPU.
- The script has **not been run yet**, because this PC cannot run PyTorch. Expect small fixes on
  the first Colab run.

## Honest expectations

- No forecast is 100% accurate, and latency cannot be zero. Each member needs the latest analysis
  first: GFS is about 4 h after the run time, and ECMWF open data about 7–8 h.
- A member is called "better" only if it beats ECMWF IFS on the sealed test period with a
  bootstrap significance test (see the main plan).

Made by OdishaWeatherman using scientific multi-model analysis. For official updates, follow IMD.
