"""Build the expanded report and viva deck from the committed experiment."""

import json
from collections import defaultdict
from pathlib import Path
from statistics import mean, stdev
from xml.sax.saxutils import escape

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

from build_deliverables import (
    INK, METRIC_NAMES, MODELS, REFERENCES, TEAL, accuracy_chart, footer,
    illustration, methodology_diagram, records, records_without_header, table,
)


RESULTS = Path("results")
SUBMISSION = Path("submission")
STUDENTS = (
    "M. Abdullah Khan (24F-0038)",
    "Reyan Naveed (24F-0044)",
    "Syed Ahsan Ali Raza (24F-0048)",
)


def load_evidence():
    scores = {(row["model"], row["metric"]): {
        field: float(row[field]) for field in ("mean", "std", "paper_mean", "paper_sd", "difference_pp")
    } for row in records(RESULTS / "comparison.csv")}
    timings = defaultdict(list)
    for row in records(RESULTS / "fold_scores.csv"):
        timings[row["model"]].append(float(row["seconds"]))
    importance = defaultdict(list)
    for row in records(RESULTS / "feature_importance.csv"):
        importance[row["model"], row["feature"]].append(float(row["importance"]))
    ranks = {model: ", ".join(feature for _, feature in sorted(
        ((mean(values), feature) for (name, feature), values in importance.items() if name == model),
        reverse=True,
    )[:3]) for model in MODELS}
    matrix = [int(cell) for row in records_without_header(RESULTS / "xgboost_confusion_counts.csv")
              for cell in row]
    grouped = mean(float(row["accuracy"]) for row in records(RESULTS / "grouped/fold_scores.csv"))
    seeds = [scores["Decision Tree", "accuracy"]["mean"]] + [
        mean(float(row["accuracy"]) for row in records(RESULTS / f"seed-{seed}/fold_scores.csv"))
        for seed in (43, 44)
    ]
    audit = json.loads((RESULTS / "data_audit.json").read_text(encoding="utf-8"))
    return scores, timings, ranks, matrix, grouped, seeds, audit


def make_report(scores, timings, ranks, matrix, grouped, seeds, audit):
    styles = getSampleStyleSheet()
    for name in ("Title", "Heading1", "Heading2"):
        styles[name].textColor = TEAL
    styles["BodyText"].fontSize = 10.5
    styles["BodyText"].leading = 15
    styles["BodyText"].spaceAfter = 10
    styles["BodyText"].textColor = INK
    story = []

    def paragraph(text, style="BodyText"):
        story.append(Paragraph(escape(text), styles[style]))

    def section(title):
        story.append(PageBreak())
        paragraph(title, "Heading1")

    def topic(title, text):
        paragraph(title, "Heading2")
        paragraph(text)

    story.append(Spacer(1, 118))
    paragraph("Network intrusion detection on UNSW-NB15", "Title")
    paragraph("Replication of Alkhater's four-model benchmark", "Heading2")
    paragraph("CL3001 Machine Learning Lab")
    paragraph("National University of Computer and Emerging Sciences, Chiniot-Faisalabad Campus")
    for student in STUDENTS:
        paragraph(student)
    paragraph("29 November 2026")
    section("1. Abstract and research question")
    topic("Abstract", "We replicated Nouf Alkhater's 2026 comparison of four supervised classifiers on UNSW-NB15. "
          "The task was to classify each recorded network flow as normal or malicious. Pooling the two released partition "
          "files gave 257,673 flows. The CSV schema yielded 42 predictors after the identifier and label-related columns were removed. "
          "Decision Tree, Random Forest, RBF SVM, and XGBoost used the same five stratified folds. Category encoding and numeric "
          "scaling were fitted on each training fold. Random Forest had the highest mean accuracy (95.16%) and ROC-AUC (0.9925). "
          "XGBoost scored 94.82% accuracy, compared with 97% in the paper. SVM detected 98.62% of malicious flows on average, "
          "with 84.41% precision and 87.47% accuracy. Identical predictor rows crossed the split for roughly 45% of validation rows. "
          "Grouping those rows changed Decision Tree accuracy from 93.27% to 93.20%. The published 48-predictor count, unspecified "
          "fold assignment, and our accelerated SVM backend limit how directly the scores can be compared.")
    topic("What is being predicted?", "A flow record summarizes observed network traffic over a connection or interval. "
          "It may contain duration, source bytes, protocol and connection state. The output is a binary label for that record. "
          "The dataset supplies the label, so this is a supervised classification task. A false alarm sends a normal flow for "
          "review. A missed detection leaves a malicious flow unflagged.")
    topic("What the paper tested", "Alkhater [1] compared four classifiers on a common five-fold protocol and reported five "
          "metrics plus a feature-importance analysis. Table 5 ranked XGBoost first by mean accuracy, followed by Random Forest, "
          "Decision Tree and SVM. We asked whether the ranking and scores held with the released CSV schema and documented choices.")

    section("2. From CSV columns to model inputs")
    story.append(table([["Partition", "Rows", "Use in this experiment"],
                        ["Training CSV", "175,341", "Pooled before cross-validation"],
                        ["Testing CSV", "82,332", "Pooled before cross-validation"],
                        ["Total", f"{audit['rows']:,}", "One held-out prediction per row and model"]], [115, 74, 274]))
    topic("Why combine the files?", "The paper describes about 257,000 records and five-fold cross-validation. Combining "
          "these two files gives 257,673 rows, consistent with that description. The experiment uses an internal held-out fold "
          "at each iteration. A separate test using the original test partition would answer a different generalization question.")
    topic("What the 45 columns contain", "We extract label as the target (0 normal, 1 malicious). We remove id because it is a "
          "record identifier and attack_cat because it is an annotation of attack type. Giving attack_cat to the classifier would "
          "expose information about the target. The remaining 42 predictors comprise 39 numerical columns and proto, service "
          "and state. The six-column gap relative to the paper's 48 predictors remains unresolved.")
    story.append(illustration(RESULTS / "class_counts.png", 291))
    paragraph("Figure 1. The pooled data contain 93,000 normal and 164,673 malicious flows. A majority-only rule would score "
              "63.91% accuracy while detecting every malicious row and falsely flagging every normal row. This is why we inspect several metrics.")
    paragraph("The parser found zero missing cells. Median duration was 0.004285 seconds, the 95th percentile was 2.81 seconds, "
              "and the maximum was about 60 seconds. Source bytes had a median of 528 and a 95th percentile of 13,454. "
              "This range helps explain why the pipeline scales the numerical columns.")

    section("3. A fold from split to score")
    story.append(methodology_diagram())
    topic("Same split for each model", "StratifiedKFold shuffles rows with seed 42 and forms five folds with similar class "
          "proportions. In one iteration, roughly 206,138 rows train the model and roughly 51,535 rows validate it. Each row "
          "is held out once. Four models times five validation folds give 20 scored fits.")
    topic("Transforms learn from training rows", "The ordinal encoder maps the three categorical fields to integer codes. "
          "A validation category that does not occur in training receives -1. The code has no physical units or guaranteed "
          "ordering. The numerical transformer computes (x - train minimum) / (train maximum - train minimum). A validation "
          "value outside the training range can map outside [0, 1]. Neither the category map nor the scale uses validation rows.")
    topic("Why model inputs matter", "The RBF SVM measures distance in the transformed space, so a large-scale numerical "
          "feature or an arbitrary gap between category codes can affect the kernel. A tree uses ordered split thresholds. "
          "Numeric Min-Max scaling preserves order, while integer encoding of categories can still affect which categories "
          "a tree can group with a single split.")
    topic("What the held-out model returns", "Each fold produces hard labels for accuracy, precision, recall and F1. "
          "ROC-AUC uses the malicious-class probability for the tree models and the decision score for SVM. "
          "The report averages the five scores and gives their sample standard deviation. The XGBoost confusion matrix "
          "pools the held-out predictions, so its cell counts answer a question about individual rows.")

    section("4. Four models on the same inputs")
    topic("Decision Tree", "A single tree greedily chooses feature thresholds that reduce class impurity. "
          "The depth limit of 10 constrains how many decisions a row passes through and sets a simple baseline.")
    topic("Random Forest", "Each of 100 trees trains on a bootstrap sample and considers a random subset of features when "
          "splitting. Averaging tree probabilities can reduce sensitivity to a particular sample or split.")
    topic("XGBoost", "Boosting adds trees sequentially to improve the current predictions. The run used XGBoost 1.7.6 "
          "defaults with logloss as the evaluation metric. This is a different training process from averaging independent forest trees.")
    topic("RBF SVM", "The kernel lets a maximum-margin classifier model curved decision boundaries. We used C = 1 and "
          "the default gamma setting. The full run used the oneDAL CPU backend through Extension for scikit-learn 2025.1.0. "
          "A separate 12,000-train / 2,000-holdout check gave 99.9% label agreement with LibSVM. Solver differences remain "
          "a possible source of variation on the full dataset.")
    story.append(table([["Model", "Mean fit + score time per fold"]] +
                       [[model, f"{mean(timings[model]):.1f} s"] for model in MODELS], [161, 302]))
    paragraph("The times come from fold_scores.csv. They include fit and prediction and exclude feature-importance analysis. "
              "The run used Python 3.12.14, scikit-learn 1.3.2 and pandas 2.2.3 on Windows x64. "
              "See results/environment.json for the full recorded package versions.")

    section("5. Scores against Table 5")
    paragraph("The malicious label is positive. Accuracy divides correct predictions by all rows. Precision divides true alerts "
              "by all alerts. Recall divides detected malicious rows by all malicious rows. F1 takes the harmonic mean of precision "
              "and recall. ROC-AUC measures ranking across thresholds. All table entries are on the 0-100 scale. Differences are "
              "replication minus paper in percentage points.")
    rows = [["Model", "Metric", "Our mean ± SD", "Paper mean ± SD", "Gap (pp)"]]
    for model in MODELS:
        for metric, label in METRIC_NAMES.items():
            row = scores[model, metric]
            rows.append([model, label, f"{100*row['mean']:.2f} ± {100*row['std']:.2f}",
                         f"{100*row['paper_mean']:.2f} ± {100*row['paper_sd']:.2f}",
                         f"{row['difference_pp']:+.2f}"])
    story.append(table(rows, [101, 69, 103, 112, 78]))

    section("6. What changed in the replication")
    chart_scores = {model: {metric: scores[model, metric] for metric in METRIC_NAMES} for model in MODELS}
    story.append(accuracy_chart(chart_scores, 86))
    paragraph("Figure 2. The accuracy axis starts at 86%. Random Forest led XGBoost by 0.34 points in this run. "
              "The paper put XGBoost one point ahead of Random Forest.")
    topic("Rank and score tell different stories", "Random Forest scored 95.16% accuracy and 0.9925 ROC-AUC. "
          "XGBoost was 2.18 accuracy points below its published result, while its ROC-AUC was 1.19 points higher on the 0-100 scale. "
          "A ranking score can improve while performance at the chosen classification threshold falls.")
    topic("Why SVM's high recall needs context", "The SVM's 98.62% recall sits alongside 84.41% precision and 87.47% "
          "accuracy. It caught most malicious flows, and roughly 16 of every 100 predicted alerts were normal flows. "
          "Its F1 was 90.96%, close to the paper's 90%, although its accuracy was 4.53 points lower. The models can reach "
          "similar F1 scores with different alert and miss rates.")
    topic("How stable is the Decision Tree result?", f"Mean accuracies for seeds 42, 43 and 44 were "
          f"{', '.join(f'{value:.2%}' for value in seeds)}. Their sample SD was {100*stdev(seeds):.3f} percentage points. "
          "This repeat check covers Decision Tree. The other models have a five-fold mean and SD from seed 42.")

    section("7. Errors, feature importance and open questions")
    tn, fp, fn, tp = matrix
    story.append(illustration(RESULTS / "xgboost_confusion.png", 244))
    paragraph(f"Figure 3. XGBoost pooled held-out predictions. {tn:,} normal rows stayed normal and {tp:,} malicious "
              f"rows were detected. The model flagged {fp:,} normal rows ({fp/(tn+fp):.2%}) and missed {fn:,} malicious "
              f"rows ({fn/(fn+tp):.2%}). The denominators are actual normal and actual malicious rows, respectively.")
    story.append(table([["Model", "Importance method", "Top three by fold mean"],
                        ["Decision Tree", "Impurity reduction", ranks["Decision Tree"]],
                        ["Random Forest", "Impurity reduction", ranks["Random Forest"]],
                        ["SVM", "Permutation decrease in AUC", ranks["SVM"]],
                        ["XGBoost", "Gain", ranks["XGBoost"]]], [103, 147, 213]))
    paragraph("The SVM shuffle check uses up to 1,000 validation flows per fold and three repeats per feature. "
              "These rankings describe each fitted model. Importance values across methods have different scales and correlated "
              "features can share importance.")
    topic("The repeated-row check", f"The data include {audit['repeated_predictor_and_label_rows']:,} repeated predictor-and-label "
          f"rows. A matching predictor signature appeared in training for 45.0%-45.4% of held-out rows in the main folds. "
          f"Grouping identical predictor rows lowered Decision Tree accuracy to {grouped:.2%} and reduced overlap to zero. "
          "This check leaves the effect on Random Forest, XGBoost and SVM open.")

    section("8. Conclusions and sources")
    paragraph("The replication recovered the broader pattern that both ensembles led the single tree and SVM by accuracy. "
              "The ensemble order changed. Changing the predictor set can change tree splits and SVM distances. "
              "Different fold assignments can also change which repeated patterns the training set contains. "
              "The published details leave these effects unresolved. Evaluation on the original held-out partition "
              "or a separately collected network could test generalization outside the pooled cross-validation setup.")
    topic("Trace the results", "replicate.py defines the training pipeline. replication.ipynb displays its saved results. "
          "results/fold_scores.csv contains all 20 fits, comparison.csv contains the comparisons, and "
          "xgboost_confusion_counts.csv contains the four pooled cells. The data audit lists the source filenames and SHA-256 hashes.")
    paragraph("References", "Heading2")
    for index, reference in enumerate(REFERENCES, start=1):
        paragraph(f"[{index}] {reference}")
    SimpleDocTemplate(str(SUBMISSION / "project-report-expanded.pdf"), pagesize=A4,
                      leftMargin=48, rightMargin=48, topMargin=42, bottomMargin=44,
                      title="Network intrusion detection on UNSW-NB15").build(
        story, onFirstPage=footer, onLaterPages=footer)


def make_deck(scores, ranks, matrix, grouped):
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    ink, teal, light = (RGBColor.from_string(code) for code in ("172735", "006E72", "E7F3F1"))

    def text(slide, value, x, y, w, h, size, color=ink, bold=False):
        frame = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text_frame
        frame.word_wrap = True
        for index, line in enumerate(value.split("\n")):
            p = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
            p.text = line
            p.font.name, p.font.size, p.font.bold = "Aptos", Pt(size), bold
            p.font.color.rgb = color
            p.space_after = Pt(10)

    def slide(title, points, notes, *, image=None, grid=None):
        page = deck.slides.add_slide(deck.slide_layouts[6])
        page.background.fill.solid()
        page.background.fill.fore_color.rgb = RGBColor.from_string("F7FAF9")
        text(page, title, .65, .45, 12.0, 1.2, 34, teal, True)
        width = 6.1 if image else 11.95
        text(page, "\n".join(points), .68, 1.67, width, 5.3, 22)
        if image:
            page.shapes.add_picture(str(RESULTS / image), Inches(7.0), Inches(1.78), width=Inches(5.6))
        if grid:
            cells = page.shapes.add_table(len(grid), len(grid[0]), Inches(.8), Inches(2.65),
                                          Inches(11.75), Inches(3.15)).table
            for i, row in enumerate(grid):
                for j, value in enumerate(row):
                    cell = cells.cell(i, j)
                    cell.text = value
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = teal if i == 0 else light
                    font = cell.text_frame.paragraphs[0].font
                    font.name, font.size, font.bold = "Aptos", Pt(17), i == 0
                    font.color.rgb = RGBColor.from_string("FFFFFF") if i == 0 else ink
        page.notes_slide.notes_text_frame.text = notes

    slide("Which model detects malicious flows best?", [
        "UNSW-NB15 replication of Nouf Alkhater (2026)",
        "CL3001 Machine Learning Lab", *STUDENTS,
    ], "Start with the research question. We compare four supervised classifiers on the same five held-out splits. "
       "The paper ranked XGBoost first. Our run ranked Random Forest first.")
    slide("One flow becomes one prediction", [
        "A flow is a summary of observed traffic. A row can include duration, protocol and bytes sent.",
        "The classifier assigns 0 for normal or 1 for malicious. UNSW-NB15 provides the actual label.",
        "A normal flow flagged as malicious is a false alarm. An unflagged malicious flow is a missed detection.",
    ], "Connect the application to the evaluation. Analysts deal with both missed detections and false alarms, so the "
       "benchmark reports several scores. See Alkhater, Computers 15(5), 285, DOI 10.3390/computers15050285.")
    slide("Why the experiment uses 42 predictors", [
        "175,341 training rows + 82,332 testing rows = 257,673 pooled flows.",
        "From 45 columns, take label as the target, remove id, and drop attack_cat because it exposes target information.",
        "39 numeric predictors + proto, service and state.",
        "The paper reports 48 predictors. Its exact column list remains unclear.",
    ], "Two partition files match the approximate sample count in the article. We pool them to reproduce the cross-validation "
       "design. Keeping the original testing partition separate would answer a different question.")
    slide("The classes and measurements are uneven", [
        "164,673 malicious flows (63.9%) and 93,000 normal flows.",
        "Always predicting malicious would score 63.9% accuracy and flag every normal row.",
        "Median flow duration is 0.0043 s. The 95th percentile is 2.81 s.",
        "The CSV audit found zero missing cells.",
    ], "Use the majority rule to explain why a high recall in isolation can mislead. Then connect the long tail in flow "
       "duration and the large range of byte counts to Min-Max scaling.", image="class_counts.png")
    slide("Walk through one of the five folds", [
        "1. Shuffle and stratify with seed 42. Hold out about 51,535 flows and train on the other four folds.",
        "2. Fit category codes and Min-Max ranges on the training rows. Apply those transforms to the held-out rows.",
        "3. Fit each of the four models. Save hard labels and scores on the same held-out rows.",
        "Rotate the held-out fold. Every row is evaluated once per model, across 20 fits in total.",
    ], "The train minimum and maximum define scaling. Validation values can fall outside [0, 1]. Unknown categories get -1. "
       "Fitting transforms inside the fold keeps validation distributions from influencing training.")
    slide("The four models learn differently", [
        "Decision Tree uses one set of split rules. Maximum depth 10 controls the size.",
        "Random Forest averages 100 bootstrap trees. Random feature subsets diversify the trees.",
        "XGBoost adds trees one at a time to improve the current predictions. We used logloss for evaluation.",
        "RBF SVM uses distances to build a nonlinear maximum-margin boundary. C = 1. The run used oneDAL on CPU.",
    ], "The integer category codes can change which categories trees group and how far apart categories appear to the SVM. "
       "OneDAL was a runtime choice. The small backend check agreed with LibSVM on 99.9% of 2,000 predicted labels. "
       "Mean SVM fit and score took about 296 seconds per fold, excluding permutation importance.")
    slide("Five metrics answer different questions", [
        "Accuracy asks how many predictions were correct overall.",
        "Precision asks how many alerts were real. Recall asks how many malicious flows were caught.",
        "F1 summarizes precision and recall through their harmonic mean.",
        "ROC-AUC asks how well the scores rank malicious over normal flows across thresholds.",
    ], "Hard labels produce accuracy, precision, recall and F1. AUC uses the score before thresholding. Compare means on "
       "the same five validation folds and use their SD to describe fold-to-fold variation.")
    result_grid = [["Model", "Our accuracy", "Paper", "Gap (pp)", "Our F1", "Our AUC"]]
    for model in MODELS:
        accuracy = scores[model, "accuracy"]
        result_grid.append([model, f"{accuracy['mean']:.2%}", f"{accuracy['paper_mean']:.0%}",
                            f"{accuracy['difference_pp']:+.2f}", f"{scores[model, 'f1']['mean']:.2%}",
                            f"{scores[model, 'roc_auc']['mean']:.4f}"])
    slide("Random Forest and XGBoost switched places", [
        "Random Forest led our run by 0.34 percentage points.",
    ], "The paper put XGBoost first at 97%, then Random Forest at 96%. Decision Tree accuracy was closest to the paper. "
       "SVM had the largest accuracy drop. Report Table 5 comparison includes precision, recall and standard deviations.",
       grid=result_grid)
    slide("How SVM gets high recall and lower accuracy", [
        "98.62% recall means the SVM caught almost all malicious flows.",
        "84.41% precision means about 16 of every 100 flagged flows were normal.",
        "Those false alarms help explain its 87.47% accuracy.",
        "Its F1 was 90.96%, close to the paper's 90%, even with different precision and recall.",
    ], "Contrast precision and recall by changing the denominator. Precision starts with predicted alerts. Recall starts "
       "with actual malicious rows. These values are five-fold averages.")
    tn, fp, fn, tp = matrix
    slide("Read the XGBoost confusion matrix by row", [
        f"Normal rows: {tn:,} stayed normal and {fp:,} were flagged ({fp/(tn+fp):.2%}).",
        f"Malicious rows: {tp:,} were detected and {fn:,} were missed ({fn/(fn+tp):.2%}).",
        "The percentages use the actual class as their denominator.",
    ], "Walk through the top-right and bottom-left cells. We add counts from the five held-out folds. "
       "Table 6 in the paper reports 2.5% false positives and 3.2% false negatives.",
       image="xgboost_confusion.png")
    slide("What the feature rankings measure", [
        f"XGBoost's highest mean-gain features were {ranks['XGBoost']}.",
        "Decision Tree and Random Forest use impurity reduction. XGBoost uses split gain.",
        "For SVM, shuffle each feature on up to 1,000 held-out rows per fold and measure the change in ROC-AUC.",
        "These scores describe fitted models. Correlated features can share importance.",
    ], "An importance score measures how a feature contributes under one method and model. It does not identify a cause of "
       "malicious traffic. The gain table and SVM shuffle scores have different units.")
    slide("What the duplicate check can tell us", [
        "103,575 rows repeat an earlier predictor-and-label combination.",
        "About 45% of held-out rows have a matching predictor row in training under ordinary folds.",
        f"Decision Tree moved from 93.27% to {grouped:.2%} when identical predictor rows stayed together.",
        "This test covers Decision Tree. The effect on the other models remains open.",
    ], "Grouping removes overlap by predictor signature while changing how flows are assigned to folds. "
       "Three Decision Tree seeds gave mean accuracies near 93.27%. For a demo, the notebook opens the recorded analysis "
       "and fold_scores.csv gives the 20 original fit results.")
    deck.save(SUBMISSION / "viva-slides-expanded.pptx")


if __name__ == "__main__":
    scores, timings, ranks, matrix, grouped, seeds, audit = load_evidence()
    make_report(scores, timings, ranks, matrix, grouped, seeds, audit)
    make_deck(scores, ranks, matrix, grouped)
