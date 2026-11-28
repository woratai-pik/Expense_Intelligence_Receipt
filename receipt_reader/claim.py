"""ตรรกะการเบิกจ่าย: เทียบยอดที่ขอเบิกกับยอดในใบเสร็จ เสนอหมวดค่าใช้จ่าย และตัดสินสถานะพร้อมส่งบัญชี
หลักการ: ระบบไม่เดาชื่อผู้เบิก/หมวด/ยอดที่ขอเบิก ค่าเหล่านี้ผู้ใช้ต้องกรอกหรือยืนยันเอง"""
import json, os, re, copy
from decimal import Decimal, InvalidOperation
from . import validate

_CAT = None
THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
ARITH_RULES = {"R4-sum", "R4-lines", "R4-vat-incl", "R5-vat-rate", "R8-note-diff", "R8-note-total", "R8-note-vat", "R-warn"}


def parse_money(s):
    if s is None:
        return None
    t = str(s).translate(THAI_DIGITS).replace(",", "").replace("฿", "").replace("บาท", "").strip()
    if not t:
        return None
    try:
        return Decimal(t).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def categories():
    global _CAT
    if _CAT is None:
        with open(os.path.join(os.path.dirname(__file__), "..", "config", "categories.json"), encoding="utf-8") as f:
            _CAT = json.load(f)["categories"]
    return _CAT


PROVINCES = ("กรุงเทพมหานคร กระบี่ กาญจนบุรี กาฬสินธุ์ กำแพงเพชร ขอนแก่น จันทบุรี ฉะเชิงเทรา ชลบุรี ชัยนาท ชัยภูมิ ชุมพร เชียงราย เชียงใหม่ ตรัง ตราด ตาก นครนายก นครปฐม นครพนม นครราชสีมา "
             "นครศรีธรรมราช นครสวรรค์ นนทบุรี นราธิวาส น่าน บึงกาฬ บุรีรัมย์ ปทุมธานี ประจวบคีรีขันธ์ ปราจีนบุรี ปัตตานี พระนครศรีอยุธยา พังงา พัทลุง พิจิตร พิษณุโลก เพชรบุรี เพชรบูรณ์ แพร่ พะเยา ภูเก็ต "
             "มหาสารคาม มุกดาหาร แม่ฮ่องสอน ยโสธร ยะลา ร้อยเอ็ด ระนอง ระยอง ราชบุรี ลพบุรี ลำปาง ลำพูน เลย ศรีสะเกษ สกลนคร สงขลา สตูล สมุทรปราการ สมุทรสงคราม สมุทรสาคร สระแก้ว สระบุรี สิงห์บุรี สุโขทัย "
             "สุพรรณบุรี สุราษฎร์ธานี สุรินทร์ หนองคาย หนองบัวลำภู อ่างทอง อำนาจเจริญ อุดรธานี อุตรดิตถ์ อุทัยธานี อุบลราชธานี").split()


def extra_fields(cat):
    """ช่องที่ต้องกรอกเพิ่มของหมวดนั้น: [(key, label, kind)]"""
    global _XF
    try:
        _XF
    except NameError:
        with open(os.path.join(os.path.dirname(__file__), "..", "config", "categories.json"), encoding="utf-8") as f:
            _XF = json.load(f).get("extra_fields", {})
    return [tuple(x) for x in _XF.get(cat, []) if isinstance(x, list)]


def missing_extra(cat, vals):
    return [lb for k, lb, _ in extra_fields(cat) if not str((vals or {}).get(k, "")).strip()]


def trip_text(trip, cat=None):
    """สรุปรายละเอียดเฉพาะหมวดเป็นข้อความสั้น ใช้แสดงในคิวฝ่ายบัญชีและรายการของพนักงาน"""
    t = trip or {}
    parts = []
    if t.get("origin") or t.get("destination"):
        parts.append(f"{t.get('origin', '?')} → {t.get('destination', '?')}")
    if t.get("checkin"):
        parts.append(f"เข้าพัก {t['checkin']}")
    if t.get("province"):
        parts.append(f"จ.{t['province']}")
    return " · ".join(parts)


def suggest_category(items, seller_name=""):
    """คืน (หมวด, เหตุผล) หรือ (None, None) ถ้าไม่มีคำสำคัญตรง ใช้เป็นข้อเสนอเท่านั้น"""
    text = " ".join([seller_name or ""] + [i["description"] for i in items]).lower()
    best, hits = None, []
    for cat, kws in categories().items():
        h = [k for k in kws if k.lower() in text]
        if len(h) > len(hits):
            best, hits = cat, h
    return (best, "พบคำ: " + ", ".join(hits[:4])) if best else (None, None)


def recheck(ex, edits):
    """ตรวจกฎซ้ำหลังผู้ใช้แก้ค่า (ค่าที่แก้ทับค่า OCR)"""
    e2 = copy.deepcopy(ex)
    e2["fields"].pop("calc_total", None)
    for k, v in edits.items():
        if v is None or str(v).strip() == "":
            e2["fields"].pop(k, None)
        else:
            e2["fields"][k] = {"value": str(v).strip(), "source": "U", "raw": None}
    return e2, validate.validate(e2)


def evaluate(*, claimed, total, val, claimant, category, confirmed, duplicate=False):
    """คืน dict(code, label, reasons, diff) code: READY | NEEDS_REVIEW | MISMATCH"""
    reasons, mismatch = [], False
    diff = None
    if claimed is None:
        reasons.append("ยังไม่ได้กรอกยอดที่ขอเบิก")
    if total is None:
        reasons.append("ไม่มียอดรวมในใบเสร็จ (อ่านไม่ได้ ให้กรอกจากต้นฉบับ)")
    if claimed is not None and total is not None:
        diff = claimed - total
        if diff != 0:
            mismatch = True
            reasons.append(f"ยอดที่ขอเบิกไม่ตรงกับใบเสร็จ (ต่างกัน {diff:+,.2f} บาท)")
    for r in val["results"]:
        if not r["ok"] and r["rule"] in ARITH_RULES:
            reasons.append("ตรวจยอดในใบเสร็จไม่ผ่าน: " + r["message"])
        if not r["ok"] and r["rule"] == "R6-required" and "total_amount" in r["message"]:
            pass
    if not claimant.strip():
        reasons.append("ยังไม่ได้กรอกชื่อผู้เบิก")
    if not category:
        reasons.append("ยังไม่ได้เลือกหมวดค่าใช้จ่าย")
    if duplicate:
        reasons.append("พบว่าอาจเป็นใบเสร็จซ้ำกับอีกใบในรายการนี้")
    if not confirmed:
        reasons.append("ผู้ตรวจยังไม่ยืนยันว่าตรวจกับต้นฉบับแล้ว")
    code = "READY" if not reasons else ("MISMATCH" if mismatch else "NEEDS_REVIEW")
    label = {"READY": "พร้อมส่งบัญชี", "NEEDS_REVIEW": "ต้องตรวจ/กรอกเพิ่ม", "MISMATCH": "ยอดไม่ตรง"}[code]
    return {"code": code, "label": label, "reasons": reasons, "diff": diff}
