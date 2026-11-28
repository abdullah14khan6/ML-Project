# UNSW-NB15 replication

This project repeats Nouf Alkhater's 2026 comparison of four binary network traffic classifiers. Table 5 of the paper is the reference for the scores.

- [Approved paper](https://doi.org/10.3390/computers15050285)
- [UNSW dataset and citation terms](https://research.unsw.edu.au/projects/unsw-nb15-dataset)
- [CSV mirror used for this run](https://github.com/Jash-2000/Machine-Learning-Projects/tree/main/UNSW-Network_Packet_Classification)

## Run the experiment

Use Python 3.10–3.12. Install the packages with `python -m pip install -r requirements.txt`. Put the two `UNSW_NB15_*ing-set.csv` partition files in `data/`. Open `replication.ipynb` in JupyterLab, or run the commands below from the project directory.

The notebook reads the recorded results by default. Set `rerun` to `True` in the benchmark cell to train the models again and save the new run under `results/replay/`.

```sh
python replicate.py --audit-only
python replicate.py
```

The recorded full run used oneDAL for the RBF SVM. To reproduce that setup, install
`scikit-learn-intelex==2025.1.0` in the same Python environment and run
`python replicate.py --svm-backend onedal`. The default uses scikit-learn's
LibSVM backend. Both use the same features, folds, RBF kernel, and `C=1`.
The 12,000-training-row backend check agreed on 99.9% of the 2,000 predicted labels.

The default run uses seed 42. To repeat it with a different seed and keep the first run's scores, use `python replicate.py --seed 43 --output results/seed-43`.

For the Decision Tree sensitivity check, run `python replicate.py --models "Decision Tree" --group-duplicates --output results/grouped`. This puts every matching predictor signature in a single fold.

The report and slides are built from the saved scores with `python build_deliverables.py`. To regenerate them outside the bundled runtime, install ReportLab, Pillow, and python-pptx. The script writes the report PDF and both editable and PDF copies of the slides to `submission/`.

## Replication choices

- The paper gives an approximate sample count. This experiment combines the two partition files. The audit records their names, sizes, and checksums.
- The partition schema has 45 columns. Removing `id`, `attack_cat`, and the binary `label` leaves 42 predictors. The paper reports 48. The published description does not reconcile that difference.
- The audit counts repeated predictor rows. The benchmark retains them because the article does not give an explicit removal rule or a post-cleaning row count. Repeated rows can appear in different folds and affect score estimates.
- The scaler and category encoder learn from the training fold. A category first seen during validation maps to -1. Precision, recall, and F1 use the malicious label as positive.
- The run pins scikit-learn and XGBoost within the paper's stated release series. It uses pandas 2.2 and NumPy 1.26 for the local Python 3.12 environment. The paper used Python 3.10 with pandas 1.5 and NumPy 1.23.
- The importance table uses impurity reduction for Decision Tree and Random Forest, and gain-based importance for XGBoost. For SVM it measures the drop in validation ROC-AUC after shuffling each feature three times on a fixed sample of up to 1,000 rows per fold.

`results/data_audit.json` lists the verified columns and label counts. A complete five-fold run also writes `fold_scores.csv`, `comparison.csv`, and the XGBoost confusion matrix. The comparison uses percentage-point differences on the same 0–100 scale for each metric.

## Dataset audit

The two CSVs contain 257,673 rows. Of these, 93,000 are normal and 164,673 are malicious. There are no blank cells under pandas' default CSV parsing. The audit counts 103,575 rows that repeat an earlier row's predictor values and binary label, after excluding the identifier and attack category. That is about 40% of the pooled dataset.

## Results

| Model | Replication accuracy | Paper accuracy |
| --- | ---: | ---: |
| Decision Tree | 93.27% | 93% |
| Random Forest | 95.16% | 96% |
| SVM | 87.47% | 92% |
| XGBoost | 94.82% | 97% |

Random Forest led the replication. XGBoost led the published comparison.
The [full metric comparison](results/comparison.csv) includes mean scores, standard deviations, and differences.
The [report](submission/project-report.pdf) and [viva deck](submission/viva-slides.pptx) explain the experiment.
