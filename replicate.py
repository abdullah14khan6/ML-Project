"""Replicate Alkhater's four-model benchmark on the UNSW-NB15 tables."""

import argparse
import hashlib
import json
import platform
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import (
    ConfusionMatrixDisplay, accuracy_score, confusion_matrix, f1_score,
    precision_score, recall_score, roc_auc_score,
)
from sklearn.model_selection import StratifiedGroupKFold, StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import MinMaxScaler, OrdinalEncoder
from sklearn.svm import SVC
from sklearn.tree import DecisionTreeClassifier
from xgboost import XGBClassifier


CATEGORIES = ["proto", "service", "state"]
PARTITIONS = ["UNSW_NB15_training-set.csv", "UNSW_NB15_testing-set.csv"]
METRICS = ["accuracy", "precision", "recall", "f1", "roc_auc"]
# The values from Alkhater's Table 5 follow the order in METRICS.
PAPER_MEANS = {
    "Decision Tree": [.93, .92, .91, .91, .940],
    "Random Forest": [.96, .95, .95, .95, .970],
    "SVM": [.92, .91, .90, .90, .940],
    "XGBoost": [.97, .96, .96, .96, .980],
}
PAPER_SD = {
    "Decision Tree": [.012, .015, .011, .013, .008],
    "Random Forest": [.008, .009, .007, .008, .005],
    "SVM": [.018, .020, .019, .019, .012],
    "XGBoost": [.005, .006, .005, .006, .003],
}


def load_data(directory):
    paths = [directory / name for name in PARTITIONS]
    parts = [pd.read_csv(path) for path in paths]
    if set(parts[0]) != set(parts[1]) or sorted(map(len, parts)) != [82332, 175341]:
        raise ValueError("Expected matching partition headers and 82,332 / 175,341 rows.")
    # Pool both CSVs to approximate the row count reported in the paper.
    flows = pd.concat(parts, ignore_index=True)
    # The attack category is an annotation that reveals the binary target.
    features = flows.drop(columns=["id", "attack_cat", "label"])
    labels = flows["label"]
    if set(labels.unique()) != {0, 1} or features.isna().any().any():
        raise ValueError("Expected binary labels and complete predictor values.")
    audit = {
        "partitions": {
            path.name: {"rows": len(part), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            for path, part in zip(paths, parts)
        },
        "rows": len(flows),
        "csv_columns": len(flows.columns),
        "predictors": features.columns.tolist(),
        "label_counts": labels.value_counts().sort_index().to_dict(),
        "missing_by_column": flows.isna().sum().to_dict(),
        "repeated_predictor_rows": int(features.duplicated().sum()),
        "repeated_predictor_and_label_rows": int(
            features.assign(label=labels).duplicated().sum()
        ),
    }
    return features, labels, audit


def model_set(seed, svm_backend):
    svc = SVC
    if svm_backend == "onedal":
        from sklearnex.svm import SVC as IntelSVC

        svc = IntelSVC
    return {
        "Decision Tree": DecisionTreeClassifier(max_depth=10, random_state=seed),
        "Random Forest": RandomForestClassifier(n_estimators=100, random_state=seed, n_jobs=2),
        "XGBoost": XGBClassifier(eval_metric="logloss", random_state=seed, n_jobs=2),
        "SVM": svc(kernel="rbf", C=1.0, cache_size=1024),
    }


def make_splits(features, labels, seed, group_duplicates=False):
    if group_duplicates:
        # Keep rows with identical predictors together even when their labels differ.
        groups = pd.util.hash_pandas_object(features, index=False)
        folds = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=seed)
        return list(folds.split(features, labels, groups))
    folds = StratifiedKFold(n_splits=5, shuffle=True, random_state=seed)
    return list(folds.split(features, labels))


def write_eda_summary(features, output, splits, group_duplicates=False):
    hashes = pd.util.hash_pandas_object(features, index=False)
    # Measure the share of held-out rows whose predictor values also appear in training.
    overlap = [
        float(hashes.iloc[valid].isin(hashes.iloc[train]).mean())
        for train, valid in splits
    ]
    if group_duplicates and any(overlap):
        raise RuntimeError("A predictor signature crossed a grouped fold.")
    distribution = features[["dur", "sbytes", "dbytes"]].quantile([0, .5, .95, 1])
    summary = {
        "validation_signature_overlap": overlap,
        "distribution": json.loads(distribution.to_json()),
    }
    (output / "eda_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )


def benchmark(features, labels, output, seed=42, selected=None, fold_limit=5,
              group_duplicates=False, svm_backend="libsvm"):
    numeric = features.columns.difference(CATEGORIES).tolist()
    # Every model sees the same training and validation rows in each fold.
    splits = make_splits(features, labels, seed, group_duplicates)
    write_eda_summary(features, output, splits, group_duplicates)
    rows = []
    matrices = np.zeros((2, 2), dtype=int)
    importance = []
    models = model_set(seed, svm_backend)
    order = ["SVM", "Decision Tree", "Random Forest", "XGBoost"] if svm_backend == "onedal" else models
    for name in order:
        if selected and name not in selected:
            continue
        model = models[name]
        for fold, (train, valid) in enumerate(splits, start=1):
            if fold > fold_limit:
                break
            preprocessing = ColumnTransformer([
                ("numeric", MinMaxScaler(), numeric),
                # A category first seen in validation gets the reserved code -1.
                ("category", OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1),
                 CATEGORIES),
            ])
            pipeline = make_pipeline(preprocessing, model)
            started = perf_counter()
            # Learn the category codes and scaling ranges from the training fold.
            pipeline.fit(features.iloc[train], labels.iloc[train])
            inputs, actual = features.iloc[valid], labels.iloc[valid]
            predicted = pipeline.predict(inputs)
            # ROC-AUC ranks flows by their SVM score or malicious-class probability.
            scores = (pipeline.decision_function(inputs) if name == "SVM"
                      else pipeline.predict_proba(inputs)[:, 1])
            # Record zero precision if the model flags no flows in this fold.
            row = dict(model=name, seed=seed, fold=fold,
                       accuracy=accuracy_score(actual, predicted),
                       precision=precision_score(actual, predicted, zero_division=0),
                       recall=recall_score(actual, predicted, zero_division=0),
                       f1=f1_score(actual, predicted, zero_division=0),
                       roc_auc=roc_auc_score(actual, scores),
                       seconds=round(perf_counter() - started, 2))
            rows.append(row)
            # Save results after each fold so progress is visible during long runs.
            pd.DataFrame(rows).to_csv(output / "fold_scores.csv", index=False)
            print(name, fold, f"accuracy={row['accuracy']:.4f}", f"{row['seconds']}s", flush=True)
            if name == "XGBoost":
                # Pool held-out counts across folds in normal-then-malicious order.
                matrices += confusion_matrix(actual, predicted, labels=[0, 1])
            # Tree importance follows the transformed column order: numeric, then categorical.
            if name != "SVM":
                importance.extend(
                    {"model": name, "fold": fold, "feature": feature, "importance": value}
                    for feature, value in zip(numeric + CATEGORIES, model.feature_importances_)
                )
            else:
                # Sample the held-out fold to limit repeated SVM predictions during feature shuffling.
                sample = inputs.sample(n=min(1000, len(inputs)), random_state=seed)
                permutation = permutation_importance(
                    pipeline, sample, actual.loc[sample.index],
                    scoring="roc_auc", n_repeats=3, random_state=seed,
                )
                importance.extend(
                    {"model": name, "fold": fold, "feature": feature, "importance": value}
                    for feature, value in zip(sample.columns, permutation.importances_mean)
                )
        if importance:
            pd.DataFrame(importance).to_csv(output / "feature_importance.csv", index=False)
        if name == "XGBoost":
            np.savetxt(output / "xgboost_confusion_counts.csv", matrices, delimiter=",", fmt="%d")
            # Divide by each true-class total so the rows show false-alarm and miss rates.
            normalized = matrices / matrices.sum(axis=1, keepdims=True)
            plot = ConfusionMatrixDisplay(normalized, display_labels=["Normal", "Malicious"])
            plot.plot(values_format=".1%", cmap="Blues", colorbar=False)
            plot.figure_.savefig(output / "xgboost_confusion.png", dpi=160, bbox_inches="tight")
            plt.close(plot.figure_)
    scores = pd.DataFrame(rows)
    # Reserve the paper comparison for runs with all five ordinary folds.
    if fold_limit == 5 and not group_duplicates:
        summary = scores.melt(id_vars="model", value_vars=METRICS).groupby(
            ["model", "variable"], sort=False
        )["value"].agg(["mean", "std"]).reset_index().rename(columns={"variable": "metric"})
        summary["paper_mean"] = [
            PAPER_MEANS[name][METRICS.index(metric)]
            for name, metric in zip(summary["model"], summary["metric"])
        ]
        summary["paper_sd"] = [
            PAPER_SD[name][METRICS.index(metric)]
            for name, metric in zip(summary["model"], summary["metric"])
        ]
        # Multiply the score gap by 100 to express it in percentage points.
        summary["difference_pp"] = 100 * (summary["mean"] - summary["paper_mean"])
        summary.to_csv(output / "comparison.csv", index=False)
    return scores


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path, default=Path("results"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--models", nargs="+", choices=list(PAPER_MEANS))
    parser.add_argument("--folds", type=int, choices=range(1, 6), default=5)
    parser.add_argument("--audit-only", action="store_true")
    parser.add_argument("--group-duplicates", action="store_true")
    parser.add_argument("--svm-backend", choices=["libsvm", "onedal"], default="libsvm")
    args = parser.parse_args()
    features, labels, audit = load_data(args.data)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "data_audit.json").write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    environment = {
        "python": platform.python_version(),
        "system": platform.system(),
        "machine": platform.machine(),
        "svm_backend": args.svm_backend,
        "packages": {
            name: version(name)
            for name in ("numpy", "pandas", "scipy", "scikit-learn", "xgboost", "matplotlib")
        },
    }
    if args.svm_backend == "onedal":
        environment["packages"]["scikit-learn-intelex"] = version("scikit-learn-intelex")
    # A data-only audit leaves the last training run's environment record intact.
    if not args.audit_only:
        (args.output / "environment.json").write_text(
            json.dumps(environment, indent=2) + "\n", encoding="utf-8"
        )
    if args.audit_only:
        splits = make_splits(features, labels, args.seed, args.group_duplicates)
        write_eda_summary(features, args.output, splits, args.group_duplicates)
    labels.value_counts().sort_index().rename(index={0: "Normal", 1: "Malicious"}).plot.bar(
        color=["#3973a3", "#c45c38"], rot=0, ylabel="Network flows"
    )
    plt.tight_layout()
    plt.savefig(args.output / "class_counts.png", dpi=160)
    plt.close()
    print(f"{len(features):,} rows, {features.shape[1]} predictors", flush=True)
    if not args.audit_only:
        benchmark(features, labels, args.output, args.seed, args.models, args.folds,
                  args.group_duplicates, args.svm_backend)


if __name__ == "__main__":
    main()
