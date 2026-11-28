"""Build the report and viva slides from the recorded benchmark results."""

import argparse
import csv
import json
from pathlib import Path
from math import floor
from statistics import mean, stdev
from xml.sax.saxutils import escape

from PIL import Image as RasterImage
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt
from reportlab.lib import colors
from reportlab.graphics.shapes import Circle, Drawing, Line, Polygon, Rect, String
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


INK = colors.HexColor("#172735")
TEAL = colors.HexColor("#006E72")
MUTED = colors.HexColor("#455C69")
PALE = colors.HexColor("#EDF5F4")
METRIC_NAMES = {
    "accuracy": "Accuracy", "precision": "Precision", "recall": "Recall",
    "f1": "F1", "roc_auc": "ROC-AUC",
}
MODELS = ("Decision Tree", "Random Forest", "SVM", "XGBoost")
REFERENCES = [
    'N. Alkhater, "A rigorous comparative study of supervised machine learning techniques for network anomaly detection: Empirical insights from the UNSW-NB15 dataset," Computers, vol. 15, no. 5, art. 285, 2026. doi: 10.3390/computers15050285.',
    'N. Moustafa and J. Slay, "UNSW-NB15: A comprehensive data set for network intrusion detection systems," Proc. MilCIS, 2015. doi: 10.1109/MilCIS.2015.7348942.',
    'N. Moustafa and J. Slay, "The evaluation of Network Anomaly Detection Systems: Statistical analysis of the UNSW-NB15 dataset and the comparison with the KDD99 dataset," Information Security Journal, vol. 25, nos. 1-3, pp. 18-31, 2016.',
    'N. Moustafa et al., "Novel geometric area analysis technique for anomaly detection using trapezoidal area estimation on large-scale networks," IEEE Transactions on Big Data, 2017.',
    'N. Moustafa et al., "Big data analytics for intrusion detection system: Statistical decision-making using finite Dirichlet mixture models," in Data Analytics and Decision Support for Cybersecurity, Springer, 2017, pp. 127-156.',
    'M. Sarhan, S. Layeghy, N. Moustafa, and M. Portmann, "NetFlow datasets for machine learning-based network intrusion detection systems," in Big Data Technologies and Applications, Springer, 2021, pp. 117-135.',
    'UNSW Research, "The UNSW-NB15 Dataset." https://research.unsw.edu.au/projects/unsw-nb15-dataset',
]


def records(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def table(rows, widths):
    out = Table(rows, colWidths=widths, repeatRows=1, hAlign="LEFT")
    out.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), TEAL),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [PALE, colors.white]),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return out


def footer(canvas, doc):
    canvas.setFillColor(MUTED)
    canvas.setFont("Helvetica", 8)
    canvas.drawString(48, 28, "CL3001  |  UNSW-NB15 replication")
    canvas.drawRightString(doc.pagesize[0] - 48, 28, str(doc.page))


def illustration(path, width):
    with RasterImage.open(path) as source:
        aspect = source.height / source.width
    return Image(str(path), width=width, height=width * aspect, hAlign="LEFT")


def accuracy_chart(scores, lower):
    chart = Drawing(473, 173)
    left, right = 105, 453
    for tick in range(lower, 101, 2):
        x = left + (right - left) * (tick - lower) / (100 - lower)
        chart.add(Line(x, 24, x, 136, strokeColor=colors.HexColor("#C8D8DA")))
        chart.add(String(x, 10, f"{tick}%", fontSize=8, textAnchor="middle", fillColor=MUTED))
    for index, name in enumerate(MODELS):
        y = 119 - 27 * index
        chart.add(String(0, y - 2, name, fontSize=9, fillColor=INK))
        for offset, column, color in [(3, "mean", TEAL), (-5, "paper_mean", MUTED)]:
            value = 100 * float(scores[name]["accuracy"][column])
            position = (right - left) * (value - lower) / (100 - lower)
            chart.add(Circle(left + position, y + offset, 3.4, fillColor=color, strokeColor=None))
    chart.add(Circle(110, 154, 3.4, fillColor=TEAL, strokeColor=None))
    chart.add(String(120, 151, "Replication", fontSize=8, fillColor=INK))
    chart.add(Circle(197, 154, 3.4, fillColor=MUTED, strokeColor=None))
    chart.add(String(207, 151, "Paper", fontSize=8, fillColor=INK))
    return chart


def methodology_diagram():
    diagram = Drawing(473, 64)
    steps = [
        ("Pool and audit", "the two CSVs"),
        ("Split into five", "stratified folds"),
        ("Fit preprocessing", "inside training fold"),
        ("Train model and", "score held-out fold"),
    ]
    for index, (top, bottom) in enumerate(steps):
        x = 121 * index
        diagram.add(Rect(x, 13, 109, 42, fillColor=PALE, strokeColor=TEAL, strokeWidth=.5))
        for y, text in [(37, top), (24, bottom)]:
            diagram.add(String(x + 54.5, y, text, fontSize=9, textAnchor="middle", fillColor=INK))
        if index < len(steps) - 1:
            diagram.add(Line(x + 110, 34, x + 118, 34, strokeColor=TEAL))
            diagram.add(Polygon([x + 116, 31, x + 120, 34, x + 116, 37],
                                fillColor=TEAL, strokeColor=None))
    return diagram


def report(results, destination, students, scores, audit, confusion, ranks):
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle("Cover", fontName="Helvetica-Bold", fontSize=36,
                              leading=41, textColor=INK))
    styles["Heading1"].textColor = TEAL
    styles["Heading2"].textColor = INK
    styles["BodyText"].fontSize = 10.5
    styles["BodyText"].leading = 15
    styles["BodyText"].spaceAfter = 9
    styles["BodyText"].textColor = INK
    doc = SimpleDocTemplate(str(destination), pagesize=A4, leftMargin=48, rightMargin=48,
                            topMargin=45, bottomMargin=45, title="UNSW-NB15 replication")
    story = []

    def add(text, style="BodyText"):
        story.append(Paragraph(escape(text), styles[style]))

    accuracy = {name: float(scores[name]["accuracy"]["mean"]) for name in MODELS}
    winner = max(accuracy, key=accuracy.get)
    winner_auc = max(MODELS, key=lambda name: float(scores[name]["roc_auc"]["mean"]))
    tn, fp, fn, tp = confusion
    fpr, fnr = 100 * fp / (tn + fp), 100 * fn / (fn + tp)
    leading = ", ".join(ranks[:3])
    story.append(Spacer(1, 105))
    add("CL3001 Machine Learning Lab", "Heading2")
    add("Replicating a network anomaly detection benchmark", "Cover")
    story.append(Spacer(1, 20))
    add("A four-model comparison on UNSW-NB15")
    add("National University of Computer and Emerging Sciences, Chiniot-Faisalabad Campus")
    for student in students:
        add(student)
    add("29 November 2026")
    story.append(PageBreak())

    add("Abstract", "Heading1")
    add(
        "This project replicates Alkhater's comparison of four supervised classifiers for binary "
        "network anomaly detection. The UNSW-NB15 partition files supplied 257,673 labeled flows. "
        "After removing the record identifier and attack category and extracting the binary label, "
        "the experiment used 42 predictors. Decision Tree, Random Forest, RBF SVM, and XGBoost "
        "were evaluated on the same five stratified folds. Category encoding and Min-Max scaling "
        "were fitted inside each training fold. The evaluation covered accuracy, precision, recall, "
        f"F1, and ROC-AUC. {winner} had the highest mean accuracy at {accuracy[winner]:.2%}, "
        f"and {winner_auc} had the highest mean ROC-AUC. The out-of-fold XGBoost predictions gave "
        f"a false-positive rate of {fpr:.2f}% and a false-negative rate of {fnr:.2f}%. "
        "The published feature count exceeds the count available in the partition files, "
        "and roughly two in five rows repeat an earlier predictor-and-label combination. "
        "These differences limit what a close score can establish about exact reproducibility. "
        "The saved fold scores and dataset checksums document the experiment that was actually run."
    )
    add("Introduction", "Heading1")
    add("A network monitor has to decide which flows deserve investigation. Missing malicious traffic "
        "can delay a response, while frequent false alarms consume analyst time. This project uses flow "
        "summaries to test how four standard classifiers handle that decision under a common protocol.")
    add("Selected paper", "Heading1")
    add("Alkhater [1] frames detection as binary supervised learning. The study compares four "
        "classifiers on one benchmark, reports variation across five stratified folds, and examines "
        "which traffic attributes influenced model decisions. Its published accuracy ranks XGBoost "
        "first, followed by Random Forest, Decision Tree, and SVM.")
    story.append(PageBreak())

    add("Dataset and exploratory analysis", "Heading1")
    add("The two UNSW-NB15 partition files contain 45 columns each [2-7]. The target is label "
        "(0 normal, 1 malicious). The inputs describe flow duration, protocol and state, "
        "traffic volume, timing, and connection counts. The three categorical inputs are proto, "
        "service, and state. The other 39 predictors are numerical.")
    story.append(table([["Partition file", "Flow count"],
                        *[[name, f"{detail['rows']:,}"] for name, detail in audit["partitions"].items()],
                        ["Combined", f"{audit['rows']:,}"]], [318, 155]))
    story.append(Spacer(1, 14))
    add("There are 93,000 normal and 164,673 malicious flows. The malicious class accounts for "
        "63.9% of the dataset. No cells were missing under the CSV parser's default rules. "
        "The audit found 103,575 rows that repeat an earlier set of predictor values and the same "
        "binary label. Rows were retained because the paper does not give a duplicate removal rule "
        "or a post-cleaning count. The values were scaled without clipping or outlier removal.")
    story.append(illustration(results / "class_counts.png", 345))
    add("Figure 1. Class counts in the pooled partitions.")
    eda_path = results / "eda_summary.json"
    if eda_path.exists():
        eda = json.loads(eda_path.read_text(encoding="utf-8"))
        overlap = eda["validation_signature_overlap"]
        duration = eda["distribution"]["dur"]
        add(f"Median flow duration was {duration['0.5']:.4f} seconds. The 95th percentile "
            f"was {duration['0.95']:.2f} seconds and the maximum was {duration['1.0']:.2f}. "
            f"Across folds, {min(overlap):.1%} to {max(overlap):.1%} of validation rows "
            "had an identical predictor signature in the training fold.")
    story.append(PageBreak())

    add("Methodology", "Heading1")
    story.append(methodology_diagram())
    add("Figure 2. Experiment flow, read from left to right.")
    story.append(table([["Model", "Configuration"],
                        ["Decision Tree", "Maximum depth 10"],
                        ["Random Forest", "100 trees"],
                        ["SVM", "RBF kernel, C = 1.0, default gamma"],
                        ["XGBoost", "Version 1.7.6 defaults, logloss for evaluation"]],
                       [142, 331]))
    story.append(Spacer(1, 12))
    add("Implementation details", "Heading2")
    add("The run used Python 3.12 on a Windows x64 CPU, pandas 2.2.3, NumPy 1.26.4, "
        "scikit-learn 1.3.2, and XGBoost 1.7.6. Seed 42 controls the shuffled stratified folds "
        "and estimators with random settings. The same partitions are used for all models. "
        "Unseen categorical values receive the code -1. Each flow receives an out-of-fold prediction.")
    environment_path = results / "environment.json"
    if environment_path.exists():
        environment = json.loads(environment_path.read_text(encoding="utf-8"))
        if environment.get("svm_backend") == "onedal":
            add("The RBF SVM used the oneDAL CPU backend through Extension for scikit-learn "
                "2025.1.0 because the LibSVM run was taking substantially longer. "
                "A backend check with 12,000 training rows and 2,000 validation rows gave "
                "99.9% label agreement. The full benchmark kept the same RBF kernel, C, and gamma setting.")
    add("The malicious class is positive for precision, recall, and F1. ROC-AUC uses the SVM "
        "decision scores and the other models' positive-class probabilities. Standard deviations "
        "are sample standard deviations over five folds. The paper does not specify the seed "
        "or the ROC-AUC score convention used in its implementation.")
    story.append(PageBreak())

    add("Results and comparison", "Heading1")
    add("Each row compares the replication's mean and fold standard deviation with the published "
        "values in Table 5 [1]. All values are on a 0-100 scale. The difference is replication "
        "minus paper, in percentage points.")
    rows = [["Model", "Metric", "Replication", "Paper", "Difference"]]
    for name in MODELS:
        for metric, label in METRIC_NAMES.items():
            row = scores[name][metric]
            measured = f"{100 * float(row['mean']):.2f} ± {100 * float(row['std']):.2f}"
            published = f"{100 * float(row['paper_mean']):.2f} ± {100 * float(row['paper_sd']):.2f}"
            rows.append([name, label, measured, published, f"{float(row['difference_pp']):+.2f}"])
    story.append(table(rows, [102, 75, 106, 106, 84]))
    story.append(Spacer(1, 12))
    published_ranking = sorted(MODELS, key=lambda name: float(scores[name]["accuracy"]["paper_mean"]),
                               reverse=True)
    measured_ranking = sorted(MODELS, key=accuracy.get, reverse=True)
    rank_summary = "The accuracy ranking matched the paper." if measured_ranking == published_ranking else (
        "The accuracy ranking changed. The measured order was " + ", ".join(measured_ranking) + "."
    )
    add(f"{winner} led by mean accuracy and {winner_auc} led by mean ROC-AUC. "
        + rank_summary)
    story.append(PageBreak())

    add("Accuracy across the four models", "Heading1")
    lower = min(90, 2 * floor(50 * min(accuracy.values())))
    story.append(accuracy_chart(scores, lower))
    add(f"Figure 3. Mean accuracy in this run and Table 5 of the paper. The axis starts at {lower}%.")
    repeated = {42: accuracy["Decision Tree"]}
    for seed in (43, 44):
        path = results / f"seed-{seed}" / "fold_scores.csv"
        if path.exists():
            folds = records(path)
            if len(folds) == 5:
                repeated[seed] = mean(float(row["accuracy"]) for row in folds)
    if len(repeated) > 1:
        add("Repeat runs", "Heading2")
        seed_scores = ", ".join(f"seed {seed} {value:.2%}" for seed, value in repeated.items())
        add("The Decision Tree was the only model repeated with additional fold seeds. "
            f"Fold means were {seed_scores}. The mean across seeds was "
            f"{mean(repeated.values()):.2%} with a sample SD of "
            f"{100 * stdev(repeated.values()):.3f} percentage points.")
    grouped_path = results / "grouped" / "fold_scores.csv"
    if grouped_path.exists():
        grouped = records(grouped_path)
        if len(grouped) == 5:
            grouped_accuracy = mean(float(row["accuracy"]) for row in grouped)
            add("Sensitivity to repeated rows", "Heading2")
            add(f"Decision Tree accuracy was {grouped_accuracy:.2%} when identical predictor "
                f"rows were kept in the same fold, versus {accuracy['Decision Tree']:.2%} "
                "under row-level splitting. Grouping also changes which rows are evaluated "
                "together, so the difference cannot be assigned solely to duplicate exposure.")

    story.append(PageBreak())
    add("XGBoost errors and feature importance", "Heading1")
    story.append(illustration(results / "xgboost_confusion.png", 250))
    add(f"Figure 4. Pooled out-of-fold XGBoost predictions, normalized by actual class. "
        f"The model flagged {fp:,} of {tn + fp:,} normal flows ({fpr:.2f}%) and missed "
        f"{fn:,} of {fn + tp:,} malicious flows ({fnr:.2f}%). The paper reports 2.5% and 3.2%, respectively.")
    add(f"The three highest mean gain-based importances for XGBoost were {leading}. "
        "Decision Tree and Random Forest used impurity-based importance. SVM used the "
        "drop in validation ROC-AUC under feature shuffling on a fixed sample of up to "
        "1,000 rows per fold. Importance magnitudes from these methods have different meanings.")
    add("The paper describes sttl, sload, and dload as influential across its models. "
        "The published text provides no complete set of per-fold feature scores for a "
        "numerical replication of those rankings.")
    story.append(PageBreak())
    add("Limitations and future work", "Heading1")
    model, metric = max(
        ((name, key) for name in MODELS for key in METRIC_NAMES),
        key=lambda pair: abs(float(scores[pair[0]][pair[1]]["difference_pp"])),
    )
    largest = float(scores[model][metric]["difference_pp"])
    add(f"The largest gap in Table 5 was {model} {METRIC_NAMES[metric]}, "
        f"at {largest:+.2f} percentage points relative to the published mean.")
    svm_precision = float(scores["SVM"]["precision"]["mean"])
    svm_recall = float(scores["SVM"]["recall"]["mean"])
    add(f"SVM recall averaged {svm_recall:.2%}, with precision at {svm_precision:.2%}. "
        "Recall measures how many malicious flows were detected. Precision measures the share "
        "of malicious predictions that were correct.")
    add("The paper reports 48 predictors. The partition files yield 42 after excluding "
        "the identifier and both label fields. Repeated predictor rows can occur on both sides "
        "of a random split, so the measured scores may overstate performance on distinct flows. "
        "A grouped split by predictor signature and evaluation on separately collected traffic "
        "would test those two sources of uncertainty. The main comparison reports fold-to-fold "
        "variation at seed 42.")
    add("The paper reports roughly 257,000 records. Pooling the two partition CSVs is consistent "
        "with that count. The paper leaves the exact feature list, seed, and preprocessing fit "
        "scope unclear. These details limit direct comparisons of precision, recall, and ROC-AUC.")
    add("Conclusion", "Heading1")
    add(f"The replication evaluated all four models under the same validation procedure. "
        f"The best measured accuracy was {accuracy[winner]:.2%} for {winner}. "
        "The dataset manifest and fold scores make the measured comparison traceable.")
    story.append(PageBreak())
    add("References", "Heading1")
    for index, reference in enumerate(REFERENCES, start=1):
        add(f"[{index}] {reference}")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)


def make_slides(results, output, students, scores, confusion, ranks):
    slides = Presentation()
    slides.slide_width, slides.slide_height = Inches(13.333), Inches(7.5)
    navy = RGBColor.from_string("172735")
    teal = RGBColor.from_string("006E72")
    pages = []

    def text(slide, value, x, y, w, h, size, color=navy, bold=False):
        box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        box.text_frame.word_wrap = True
        for index, line in enumerate(value.split("\n")):
            paragraph = box.text_frame.paragraphs[0] if index == 0 else box.text_frame.add_paragraph()
            paragraph.text = line
            paragraph.font.name = "Aptos"
            paragraph.font.size = Pt(size)
            paragraph.font.color.rgb = color
            paragraph.font.bold = bold
            paragraph.space_after = Pt(12)

    def page(title, lines, image=None, notes="", grid=None):
        pages.append((title, lines, image, grid))
        slide = slides.slides.add_slide(slides.slide_layouts[6])
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = RGBColor.from_string("F4F8F7")
        text(slide, title, .75, .62, 11.8, 1.5, 38, teal, True)
        width = 6.3 if image else 11.7
        text(slide, "\n".join(lines), .78, 2.15, width, 4.6, 24)
        if image:
            slide.shapes.add_picture(str(image), Inches(7.15), Inches(2.08), width=Inches(5.35))
        if grid:
            chart = slide.shapes.add_table(len(grid), len(grid[0]), Inches(.85), Inches(3.05),
                                           Inches(11.6), Inches(2.85)).table
            for row_index, values in enumerate(grid):
                for column_index, value in enumerate(values):
                    cell = chart.cell(row_index, column_index)
                    cell.text = value
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = teal if row_index == 0 else RGBColor.from_string("E0F0EE")
                    font = cell.text_frame.paragraphs[0].font
                    font.name, font.size = "Aptos", Pt(20)
                    font.color.rgb = RGBColor.from_string("FFFFFF") if row_index == 0 else navy
                    font.bold = row_index == 0
        slide.notes_slide.notes_text_frame.text = notes

    page("Which model best detects malicious network flows?", [
        "An UNSW-NB15 replication of Alkhater (2026)",
        "CL3001 Machine Learning Lab", *students,
    ], notes="Explain that the task is binary classification. The study compares four supervised models on labeled flow summaries.")
    page("The dataset has 257,673 flows", [
        "93,000 normal and 164,673 malicious.",
        "42 predictors in the CSVs. The paper reports 48.",
        "About 40% of rows repeat earlier predictor and label values.",
    ], results / "class_counts.png",
        notes="Explain why id and attack_cat were dropped. The first is an identifier and the second reveals the label.")
    page("Four models, the same five folds", [
        "Decision Tree · maximum depth 10",
        "Random Forest · 100 trees",
        "SVM · RBF kernel, C = 1",
        "XGBoost · default configuration with logloss",
        "Encoding and scaling are fitted inside each training fold.",
    ], notes="Walk through one fold. The encoder and scaler are fitted on the training rows and then applied to validation rows.")
    grid = [["Model", "Our accuracy", "Paper accuracy", "Our ROC-AUC"]]
    for name in MODELS:
        acc, auc = scores[name]["accuracy"], scores[name]["roc_auc"]
        grid.append([name, f"{float(acc['mean']):.2%}", f"{float(acc['paper_mean']):.0%}",
                     f"{float(auc['mean']):.3f}"])
    best = max(MODELS, key=lambda name: float(scores[name]["accuracy"]["mean"]))
    page("What the replication measured", [f"{best} had the highest mean accuracy."], grid=grid,
         notes="State the ranking and point to the full metric table in the report. Accuracy uses predicted labels. ROC-AUC measures how well scores rank malicious flows above normal ones.")
    tn, fp, fn, tp = confusion
    page("How XGBoost got it wrong", [
        f"{fp:,} false alarms among {tn + fp:,} normal flows.",
        f"{fn:,} missed detections among {fn + tp:,} malicious flows.",
        "Highest mean gain: " + ", ".join(ranks[:3]) + ".",
    ], results / "xgboost_confusion.png",
        notes="Read the confusion matrix by actual class. A false positive is a false alarm. A false negative is a missed malicious flow.")
    limitations = [
        "The paper's exact feature list and seed remain unclear.",
        "About 45% of held-out rows had an identical predictor row in training.",
    ]
    grouped_path = results / "grouped" / "fold_scores.csv"
    if grouped_path.exists():
        grouped = records(grouped_path)
        if len(grouped) == 5:
            grouped_accuracy = mean(float(row["accuracy"]) for row in grouped)
            standard_accuracy = float(scores["Decision Tree"]["accuracy"]["mean"])
            limitations.append(f"Decision Tree accuracy was {standard_accuracy:.2%} with random folds "
                               f"and {grouped_accuracy:.2%} with duplicates grouped.")
    page("How to interpret the comparison", limitations,
         notes="Describe how identical predictors can appear in training and validation. Grouping tests this issue for Decision Tree.")
    slides.save(output / "viva-slides.pptx")

    # The PDF uses the same text and charts for a viewer-independent copy.
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("SlideTitle", fontName="Helvetica-Bold", fontSize=35,
                                 leading=40, textColor=TEAL, spaceAfter=20)
    line_style = ParagraphStyle("SlideLine", parent=styles["BodyText"], fontSize=21,
                                leading=27, spaceAfter=12, textColor=INK)
    document = SimpleDocTemplate(str(output / "viva-slides.pdf"), pagesize=(960, 540),
                                 leftMargin=54, rightMargin=54, topMargin=44, bottomMargin=45)
    story = []
    for title, lines, image, grid in pages:
        if story:
            story.append(PageBreak())
        story.append(Paragraph(escape(title), title_style))
        content = [Paragraph(escape(line), line_style) for line in lines]
        if image:
            story.append(Table([[content, illustration(image, 370)]], colWidths=[455, 390],
                               style=TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")])))
        else:
            story.extend(content)
        if grid:
            story.append(table(grid, [180, 180, 180, 180]))
    document.build(story)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("results"))
    parser.add_argument("--output", type=Path, default=Path("submission"))
    parser.add_argument("--students", nargs="+", default=[
        "M. Abdullah Khan (24F-0038)",
        "Reyan Naveed (24F-0044)",
        "Syed Ahsan Ali Raza (24F-0048)",
    ])
    args = parser.parse_args()
    folded = records(args.results / "fold_scores.csv")
    if len(folded) != 20 or {
        (row["model"], int(row["fold"])) for row in folded
    } != {(model, fold) for model in MODELS for fold in range(1, 6)}:
        raise ValueError("The report needs five recorded folds for each model.")
    scores = {name: {} for name in MODELS}
    for row in records(args.results / "comparison.csv"):
        scores[row["model"]][row["metric"]] = row
    audit = json.loads((args.results / "data_audit.json").read_text(encoding="utf-8"))
    confusion = [int(value) for row in records_without_header(
        args.results / "xgboost_confusion_counts.csv"
    ) for value in row]
    if len(confusion) != 4 or sum(confusion) != audit["rows"]:
        raise ValueError("The confusion matrix must cover the pooled dataset once.")
    importance = {}
    for row in records(args.results / "feature_importance.csv"):
        if row["model"] == "XGBoost":
            importance.setdefault(row["feature"], []).append(float(row["importance"]))
    ranks = sorted(importance, key=lambda feature: mean(importance[feature]), reverse=True)
    args.output.mkdir(parents=True, exist_ok=True)
    report(args.results, args.output / "project-report.pdf", args.students, scores, audit,
           confusion, ranks)
    make_slides(args.results, args.output, args.students, scores, confusion, ranks)


def records_without_header(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.reader(stream))


if __name__ == "__main__":
    main()
