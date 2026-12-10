import argparse
import json
import os
import platform
import subprocess
import sys
from dataclasses import asdict
from decimal import Decimal
from hashlib import file_digest
from io import BytesIO
from math import ceil
from pathlib import Path
from statistics import mean, median
from time import perf_counter
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from backend.receipts import ocr_engine, service
from backend.receipts.api_schemas import ConfirmedReceiptRequest
from backend.receipts.storage import ReceiptExpenseStorage
from tests.receipt_batch55_cases import CASES

DEFAULT_OUTPUT = Path(".pytest_cache/batch55/benchmark")
FIELDS = ("merchant", "date", "amount", "currency", "category", "financial")
LAYOUTS = {
    "till": (630, 34, 31, 55),
    "invoice": (1000, 55, 36, 60),
    "wide": (1380, 76, 48, 78),
    "narrow": (500, 25, 24, 48),
}
REPRESENTATIVES = ("R02", "R18", "R30")


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def generate(output):
    images = output / "images"
    images.mkdir(parents=True, exist_ok=True)
    manifest = []
    for case in CASES:
        width, margin, size, step = LAYOUTS[case.layout]
        paper, ink = (218, 167) if case.treatment == "low-contrast" else (252, 25)
        height = 2 * margin + (len(case.body) + 3) * step
        image = Image.new("L", (width, height), paper)
        draw = ImageDraw.Draw(image)
        font = ImageFont.truetype("arial.ttf" if case.layout in {"wide", "invoice"} else "consola.ttf", size)
        title = ImageFont.truetype("arialbd.ttf", size + 4)
        y = margin
        printed = []
        if case.layout == "invoice" or case.merchant is None:
            draw.text((margin, y), "TAX INVOICE", font=font, fill=ink, anchor="lt")
            printed.append("TAX INVOICE")
            y += step
        if case.merchant:
            centered = case.layout in {"till", "narrow"}
            draw.text((width // 2 if centered else margin, y), case.merchant, font=title, fill=ink,
                      anchor="mt" if centered else "lt")
            printed.append(case.merchant)
            y += step
        if case.layout in {"till", "narrow", "invoice"}:
            draw.line((margin, y, width - margin, y), fill=ink)
            y += step // 2
        for line in case.body:
            label, separator, value = line.partition("\t")
            draw.text((margin, y), label, font=font, fill=ink, anchor="lt")
            if separator:
                draw.text((width - margin, y), value, font=font, fill=ink, anchor="rt")
            printed.append(line)
            y += step
        if case.treatment == "rotate":
            image = image.rotate(12, expand=True, fillcolor=paper, resample=Image.Resampling.BICUBIC)
        if case.treatment == "sideways":
            image = image.transpose(Image.Transpose.ROTATE_90)
        if case.treatment == "blur":
            image = image.filter(ImageFilter.GaussianBlur(2.3))
        if case.treatment == "jpeg":
            encoded = BytesIO()
            image.save(encoded, format="JPEG", quality=50)
            encoded.seek(0)
            with Image.open(encoded) as intermediate:
                image = intermediate.copy()
        path = images / (case.id + (".jpg" if case.treatment == "jpeg" else ".png"))
        if case.treatment == "jpeg":
            image.save(path, quality=27)
        else:
            image.save(path)
        record = asdict(case)
        record["unavailable"] = dict(case.unavailable)
        record["printed"] = printed
        record["path"] = path.relative_to(output).as_posix()
        record["size"] = list(image.size)
        with path.open("rb") as image_file:
            record["sha256"] = file_digest(image_file, "sha256").hexdigest()
        manifest.append(record)
    write_json(output / "manifest.json", manifest)
    return manifest


def measure(processor, source):
    durations = {}

    def timed(name, call):
        def run(*args, **kwargs):
            started = perf_counter()
            try:
                return call(*args, **kwargs)
            finally:
                durations[name] = perf_counter() - started
        return run

    engine = processor._ocr
    with (
        patch.object(ocr_engine, "_create_rapidocr", timed("initialization", ocr_engine._create_rapidocr)),
        patch.object(service, "load_receipt_image", timed("validation", service.load_receipt_image)),
        patch.object(service, "preprocess_receipt_image", timed("preprocessing", service.preprocess_receipt_image)),
        patch.object(engine, "recognize", timed("recognize_including_init", engine.recognize)),
        patch.object(service, "extract_receipt", timed("extraction", service.extract_receipt)),
        patch.object(service, "suggest_category", timed("categorization", service.suggest_category)),
        patch.object(service, "verify_financial_consistency",
                     timed("financial_verification", service.verify_financial_consistency)),
    ):
        receipt = timed("total", processor.process)(source)
    durations["validation_and_preprocessing"] = durations["validation"] + durations["preprocessing"]
    durations["ocr"] = durations["recognize_including_init"] - durations.get("initialization", 0)
    durations["extraction_and_categorization"] = durations["extraction"] + durations["categorization"]
    return receipt, durations


def compare(field, expected, actual):
    if actual is None:
        return "missing"
    if field == "merchant":
        expected = " ".join(expected.casefold().split())
        actual = " ".join(actual.casefold().split())
    if field == "amount":
        expected, actual = Decimal(expected), Decimal(actual)
    return "pass" if actual == expected else "incorrect"


def uncertainty(field, reason, actual, warnings):
    warning = " ".join(warnings).casefold()
    if reason == "locale ambiguous" and "ambiguous numeric transaction date" in warning:
        return "review"
    if actual is None:
        return "abstained"
    if field == "currency" and reason == "ambiguous symbol" and actual == "$" and "ambiguous" in warning:
        return "review"
    return "incorrect"


def score(record, receipt):
    result = receipt.model_dump(mode="json")
    result["financial"] = result["financial_verification"]["status"]
    outcomes = {}
    for field in FIELDS:
        if field in record["unavailable"]:
            outcomes[field] = uncertainty(field, record["unavailable"][field], result[field], result["warnings"])
        else:
            outcomes[field] = compare(field, record[field], result[field])
    return {
        "id": record["id"], "expected": {field: record[field] for field in FIELDS},
        "actual": {field: result[field] for field in FIELDS}, "outcomes": outcomes,
        "warnings": result["warnings"], "ocr_text": result["raw_text"],
        "financial_verification": result["financial_verification"],
    }


def metric(numerator, denominator):
    return {"numerator": numerator, "denominator": denominator,
            "percent": 100 * numerator / denominator if denominator else None}


def metrics(manifest, rows):
    totals = {}
    available, unavailable, complete = [], [], []
    for field in FIELDS:
        observed = [row["outcomes"][field] for record, row in zip(manifest, rows)
                    if field not in record["unavailable"]]
        totals[field] = metric(observed.count("pass"), len(observed))
        if field != "financial":
            available.extend(observed)
    for record, row in zip(manifest, rows):
        outcomes = row["outcomes"]
        unavailable.extend(outcomes[field] for field in record["unavailable"])
        if not record["unavailable"]:
            complete.append(all(outcomes[field] == "pass" for field in FIELDS if field != "financial"))
    totals["complete_extraction"] = metric(sum(complete), len(complete))
    totals["appropriate_abstention_or_review"] = metric(
        unavailable.count("abstained") + unavailable.count("review"), len(unavailable),
    )
    totals["incorrect_extraction"] = metric(available.count("incorrect") + unavailable.count("incorrect"),
                                           len(available) + len(unavailable))
    totals["missing_when_available"] = metric(available.count("missing"), len(available))
    return totals


def statistics(values):
    return {
        "n": len(values), "min": min(values), "max": max(values), "mean": mean(values),
        "median": median(values), "p95": sorted(values)[ceil(len(values) * 0.95) - 1] if len(values) >= 20 else None,
    }


def storage_samples(output, count):
    sample = ConfirmedReceiptRequest(
        date="2025-01-16", merchant="ALDER WREN GROCERY", amount="354.00", category="Food",
        currency="INR", inr_confirmed=True, amount_source="manual", review_token="ab." + "0" * 64,
    )
    durations = []
    destination = output / "storage-timing"
    destination.mkdir(exist_ok=True)
    for index in range(count):
        path = destination / f"sample-{index}.csv"
        path.write_bytes(b"Date,Category,Amount,Description\r\n2025-01-01,Food,12.50,DUSK WREN\r\n")
        storage = ReceiptExpenseStorage(path)
        started = perf_counter()
        storage.append(sample)
        durations.append(perf_counter() - started)
    return durations


def run(output, repeats):
    manifest = generate(output)
    paths = {record["id"]: output / record["path"] for record in manifest}
    cold = []
    for receipt_id in REPRESENTATIVES:
        started = perf_counter()
        child = subprocess.run(
            [sys.executable, "-m", __spec__.name, "--cold-child", str(paths[receipt_id])],
            capture_output=True, check=True, text=True, encoding="utf-8", timeout=180,
        )
        elapsed = perf_counter() - started
        cold.append({"id": receipt_id, "process_wall": elapsed, **json.loads(child.stdout.splitlines()[-1])})
    processor = service.ReceiptProcessingService()
    rows = []
    for record in manifest:
        source = paths[record["id"]].read_bytes()
        receipt = processor.process(source)
        rows.append(score(record, receipt))
        print(record["id"], rows[-1]["outcomes"], flush=True)
    write_json(output / "results.json", rows)
    write_json(output / "metrics.json", metrics(manifest, rows))

    sources = {receipt_id: paths[receipt_id].read_bytes() for receipt_id in REPRESENTATIVES}
    warm = []
    for _ in range(repeats):
        for receipt_id, source in sources.items():
            _, durations = measure(processor, source)
            warm.append({"id": receipt_id, **durations})
    storage = storage_samples(output, len(warm))
    stages = tuple(key for key in warm[0] if key != "id")
    write_json(output / "performance.json", {
        "environment": {"python": sys.version, "os": platform.platform(), "cpu": platform.processor(),
                        "logical_processors": os.cpu_count()},
        "unit": "seconds", "cold_samples": cold, "warm_samples": warm, "storage_samples": storage,
        "cold_summary": {key: statistics([item[key] for item in cold])
                         for key in ("process_wall", "initialization", "total", "ocr")},
        "warm_summary": {stage: statistics([item[stage] for item in warm]) for stage in stages},
        "warm_by_image": {receipt_id: statistics([item["total"] for item in warm if item["id"] == receipt_id])
                          for receipt_id in sources},
        "storage_summary": statistics(storage),
    })


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--warm-repeats", type=int, default=8, choices=range(1, 101), metavar="1..100")
    parser.add_argument("--generate-only", action="store_true")
    parser.add_argument("--cold-child", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.cold_child:
        _, times = measure(service.ReceiptProcessingService(), args.cold_child.read_bytes())
        print(json.dumps(times))
    elif args.generate_only:
        generate(args.output)
    else:
        run(args.output, args.warm_repeats)


if __name__ == "__main__":
    main()
