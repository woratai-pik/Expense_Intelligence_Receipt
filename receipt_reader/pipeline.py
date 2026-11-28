from decimal import Decimal

from . import ocr, extract, validate, store, quality

# เตรียมภาพ 3 แบบ อ่านทีละรอบ เลือกรอบที่ตัวเลขลงตัวกันที่สุด
PASSES = ("gray", "adaptive", "otsu")
FILL = ("seller_tax_id", "subtotal", "vat_amount", "total_amount", "issue_date", "document_no")
GOOD_SCORE = 10  # คะแนนที่ถือว่าลงตัวครบ หยุดอ่านรอบถัดไปได้


def _d(ex, k):
    try:
        return Decimal(ex["fields"][k]["value"])
    except Exception:
        return None


def consistency(ex):
    """คะแนนความน่าเชื่อถือของผลอ่านหนึ่งรอบ: ฟิลด์สำคัญครบ และตัวเลขลงตัวกันเอง (ยอดก่อนภาษี+VAT=ยอดรวม)"""
    sc = sum(1 for k in ("seller_tax_id", "issue_date", "document_no", "total_amount") if k in ex["fields"])
    sub, vat, tot = _d(ex, "subtotal"), _d(ex, "vat_amount"), _d(ex, "total_amount")
    if sub is not None and tot is not None:
        sc += 1
        if vat is not None and abs(sub + vat - tot) <= Decimal("0.05"):
            sc += 3
        elif vat is None and sub == tot:
            sc += 2
    items = [Decimal(i["line_amount"]) for i in ex["line_items"]]
    if items and sub is not None and abs(sum(items) - sub) <= Decimal("0.05"):
        sc += 2
    return sc


def read_images(images):
    """อ่านหลายรอบ เลือกรอบที่ตัวเลขลงตัวที่สุด แล้วเติมฟิลด์ที่ขาดจากรอบอื่น คืน (ข้อความ, คำ, ผลสกัด)"""
    header = "".join(ocr.ocr_header(im) + "\n" for im in images)
    runs = []
    for mode in PASSES:
        text, words = "", []
        try:
            for im in images:
                t, w = ocr.ocr_image(im, mode=mode)
                text += t + "\n"
                words += w
        except Exception:
            if runs:
                continue
            raise
        ex = extract.extract(text, header)
        runs.append((consistency(ex), text, words, ex))
        if runs[-1][0] >= GOOD_SCORE:
            break
    runs.sort(key=lambda r: -r[0])
    _, text, words, ex = runs[0]
    tins = [r[3]["fields"]["seller_tax_id"]["value"] for r in runs if "seller_tax_id" in r[3]["fields"]]
    if len(set(tins)) > 1:  # แต่ละรอบอ่านเลขภาษีไม่ตรงกัน ใช้ค่าที่ได้เสียงข้างมาก (เสมอ = ใช้ของรอบที่ดีที่สุด)
        best = max(set(tins), key=lambda t: (tins.count(t), t == ex["fields"].get("seller_tax_id", {}).get("value")))
        if tins.count(best) > 1:
            ex["fields"]["seller_tax_id"] = dict(ex["fields"].get("seller_tax_id", {"raw": None}), value=best, source="vote")
    for _, _, _, other in runs[1:]:
        for k in FILL:
            if k not in ex["fields"] and k in other["fields"]:
                ex["fields"][k] = dict(other["fields"][k], source="merged")
    extract.finalize_totals(ex)
    nm = ex["fields"].get("seller_name")
    if nm and len(images) == 1:
        try:
            better = ocr.reread_name(images[0], words, nm["value"])
            if better and better != nm["value"]:
                ex["fields"]["seller_name"] = dict(nm, value=extract._clean_name(better), source="reread")
        except Exception:
            pass
    return text, words, ex


def field_conf(words, ex):
    """ความมั่นใจต่อฟิลด์ = ค่าต่ำสุดของ conf คำที่ตรงกับค่า raw/ค่าที่สกัดได้ (ประมาณการ ยังไม่ผ่านการสอบเทียบ)"""
    out = {}
    for k, v in ex["fields"].items():
        needle = str(v.get("raw") or v["value"]).replace(",", "")
        toks = [t for t in needle.split() if t]
        cs = [w["conf"] for w in words if any(t and (t in w["text"].replace(",", "") or w["text"].replace(",", "") in t) for t in toks)]
        if cs:
            out[k] = min(cs)
    return out


def process(path, db="receipts.db", user="system", store_dir="originals"):
    c = store.connect(db)
    digest = store.sha256(path)
    dup = store.is_duplicate(c, digest)
    text, words, ex = read_images(ocr.load_images(path))
    fc = field_conf(words, ex)
    val = validate.validate(ex, field_conf=fc, duplicate=bool(dup))
    if dup:
        return {"duplicate_of": dup["id"], "lane": "C", "validation": val, "extracted": ex}
    did = store.save(c, path, digest, text, ex, val, fc, store_dir, user)
    return {"document_id": did, "lane": val["lane"], "extracted": ex, "field_confidence": fc, "validation": val, "raw_text": text}


def analyze(path):
    """อ่านอย่างเดียว ไม่บันทึกไฟล์/ฐานข้อมูล (ใช้กับเว็บที่ไม่ควรเก็บข้อมูลผู้ใช้)"""
    import time
    t0 = time.perf_counter()
    images = ocr.load_images(path)
    text, words, ex = read_images(images)
    fc = field_conf(words, ex)
    val = validate.validate(ex, field_conf=fc)
    from . import outcome
    return {"text": text, "extracted": ex, "field_confidence": fc, "validation": val, "quality": quality.check(images, words, ex),
            "outcome": outcome.assess(ex, val, text), "elapsed_s": round(time.perf_counter() - t0, 2)}
