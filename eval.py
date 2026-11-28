"""ประเมินระบบกับ ground_truth.json  ใช้: python3 eval.py <โฟลเดอร์ชุดข้อมูล> [out.json]"""
import sys, os, json, re, glob
from decimal import Decimal
from multiprocessing import Pool
from receipt_reader import pipeline

D = sys.argv[1]
GT = {g["file"]: g for g in json.load(open(os.path.join(D, "ground_truth.json"), encoding="utf-8"))}


def gt_date(s):
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", s or "")
    return f"{int(m[3]) - 543:04d}-{m[2]}-{m[1]}" if m else None


def gt_type(t):
    if "อย่างย่อ" in t: return "abbreviated_tax_invoice"
    if t.startswith("ใบกำกับภาษี"): return "full_tax_invoice"
    return "receipt"


def run(path):
    try:
        r = pipeline.analyze(path)
        return path, {"fields": {k: v["value"] for k, v in r["extracted"]["fields"].items()}, "doc_type": r["extracted"]["doc_type"],
                      "items": r["extracted"]["line_items"], "lane": r["validation"]["lane"],
                      "fails": [(x["rule"], x["message"]) for x in r["validation"]["results"] if not x["ok"]],
                      "outcome": r["outcome"]["overall"], "rules": {x["rule"]: x["outcome"] for x in r["outcome"]["rules"]}, "elapsed_s": r["elapsed_s"]}
    except Exception as e:
        return path, {"error": str(e)}


def dec(x):
    try: return Decimal(str(x))
    except Exception: return None


def norm(s): return re.sub(r"\s+", "", (s or "")).replace("ํา", "ำ")


def compare(g, p):
    f, c = p["fields"], {}
    c["doc_type"] = p["doc_type"] == gt_type(g["document_type"])
    c["invoice_no"] = f.get("document_no") == g["invoice_number"]
    c["date"] = f.get("issue_date") == gt_date(g["date"]) if g["date"] else "issue_date" not in f
    c["seller_name"] = norm(f.get("seller_name")) == norm(g["seller_name"])
    c["seller_tax_id"] = f.get("seller_tax_id") == g["seller_tax_id"] if g["seller_tax_id"] else "seller_tax_id" not in f
    for k, gk in (("subtotal", "subtotal"), ("vat_amount", "vat"), ("total_amount", "total")):
        pv, gv = dec(f.get(k)), dec(g[gk])
        c[k] = (pv == gv) or (k == "vat_amount" and pv is None and gv == 0)  # VAT 0/ไม่ระบุ ถือว่าตรงเมื่อเอกสารไม่ระบุ VAT
    ga = sorted(dec(i["amount"]) for i in g["items"]); pa = sorted(dec(i["line_amount"]) for i in p["items"])
    c["items_amounts"] = ga == pa
    c["items_desc"] = sorted(norm(i["description"]) for i in g["items"]) == sorted(norm(i["description"]) for i in p["items"])
    return c


def pct(a, b): return f"{100 * a / b:.1f}% ({a}/{b})" if b else "ไม่มีข้อมูล (n=0)"


def should_pass(g):
    """ใบที่ควรได้ PASS ตามกติกา: ไม่มีข้อผิดพลาดที่ตั้งใจใส่ และเป็นใบกำกับภาษีที่ R1 รับ"""
    return not g["expected_errors"] and gt_type(g["document_type"]) == "full_tax_invoice"


def print_kpi(out):
    """ตาราง KPI ตามเอกสาร A1: ระบุ n ทุกตัว ตัวที่ชุดข้อมูลนี้วัดไม่ได้แจ้งว่า 'ไม่ได้วัด' ไม่เดาตัวเลข"""
    ok = [v for v in out.values() if v["cmp"]]
    cells = [x for v in ok for x in v["cmp"].values()]
    money = [v["cmp"][k] for v in ok for k in ("subtotal", "vat_amount", "total_amount")]
    bad = [v for v in ok if not should_pass(GT[v["file"]])]
    good = [v for v in ok if should_pass(GT[v["file"]])]
    fa = sum(1 for v in bad if v["pred"]["outcome"] == "PASS")
    fr = sum(1 for v in good if v["pred"]["outcome"] != "PASS")
    def pass_wo_tin(v):  # ตัด R4 ออกเมื่อเลขผู้เสียภาษีในชุดทดสอบเป็นเลขสมมติ (checksum ไม่ผ่านโดยตั้งใจ)
        rs = {k: x for k, x in v["pred"]["rules"].items() if not (k == "R4" and GT[v["file"]].get("synthetic_tax_id"))}
        return "FAIL" not in rs.values() and "REVIEW" not in rs.values()
    fr2 = sum(1 for v in good if not pass_wo_tin(v))
    t = sorted(v["pred"]["elapsed_s"] for v in ok)
    q = lambda p: t[min(len(t) - 1, int(round(p * (len(t) - 1))))] if t else None
    dist = {k: sum(1 for v in ok if v["pred"]["outcome"] == k) for k in ("PASS", "REVIEW", "FAIL")}
    print("\n=== KPI ตามเอกสาร A1 (n = จำนวนใบที่ใช้วัด) ===")
    rows = [("Field exact match (ทุกช่อง)", "เทียบ ground truth ราย field", "≥ 95%", pct(sum(cells), len(cells))),
            ("  └ ยอดเงิน/VAT", "subtotal, VAT, total", "—", pct(sum(money), len(money))),
            ("Buyer Tax ID ถูกครบ 13 หลัก", "ไม่ได้อ่านผู้ซื้อในโหมดเบิกค่าใช้จ่าย", "≥ 98%", "ไม่ได้วัด"),
            ("False acceptance", "ใบผิดที่ระบบให้ PASS", "≤ 2%", pct(fa, len(bad))),
            ("False rejection", "ใบถูกที่ระบบไม่ให้ PASS", "≤ 15%", pct(fr, len(good))),
            ("Duplicate recall", "ต้องมีชุดเอกสารซ้ำที่เตรียมไว้", "100%", "ไม่ได้วัดในชุดนี้"),
            ("Category accuracy", "ต้องมีหมวดที่ label ไว้", "≥ 90%", "ไม่ได้วัดในชุดนี้"),
            ("เวลาประมวลผลต่อใบ P50 / P95", "เวลาจริงของ pipeline", "P95 ≤ 15 วินาที", f"{q(0.5)} / {q(0.95)} วินาที (n={len(t)})" if t else "ไม่มีข้อมูล"),
            ("ต้นทุนต่อเอกสาร", "ไม่เรียกบริการภายนอก", "0 บาท", "0 บาท"),
            ("ช่องที่ผู้ใช้ต้องพิมพ์เองต่อใบ", "วัดจากการใช้งานจริง", "≤ 1 ช่อง", "ไม่ได้วัดในชุดนี้ (ดูหน้า KPI ของฝ่ายบัญชี)"),
            ("เวลาที่ฝ่ายบัญชีใช้ตรวจต่อใบ", "ต้องจับเวลาผู้ทดสอบ", "≤ 30 วินาที", "ไม่ได้วัด")]
    rows.insert(5, ("  └ ไม่นับ R4 เมื่อ Tax ID เป็นเลขสมมติ", "ชุดทดสอบใช้เลขที่ checksum ไม่ผ่านโดยตั้งใจ", "≤ 15%", pct(fr2, len(good))))
    for k, how, tgt, res in rows:
        print(f"  {k:34s} เป้า {tgt:16s} ผล {res}   [{how}]")
    print(f"  การกระจายผลรวม (n={len(ok)}): PASS={dist['PASS']} REVIEW={dist['REVIEW']} FAIL={dist['FAIL']}")


if __name__ == "__main__":
    files = sorted(glob.glob(os.path.join(D, "receipt_*.png")) + glob.glob(os.path.join(D, "receipt_*_scan.jpg")) + glob.glob(os.path.join(D, "receipt_*.pdf")))
    with Pool(4) as pool:
        res = dict(pool.map(run, files))
    out = {}
    for path, p in res.items():
        b = os.path.basename(path); key = b.split(".")[0].replace("_scan", ""); kind = "scan" if "_scan" in b else b.rsplit(".", 1)[1]
        out[b] = {"kind": kind, "file": key, "pred": p, "cmp": None if "error" in p else compare(GT[key], p)}
    json.dump(out, open(sys.argv[2] if len(sys.argv) > 2 else "/tmp/eval.json", "w"), ensure_ascii=False, indent=1, default=str)
    for kind in ("png", "scan", "pdf"):
        rows = [v for v in out.values() if v["kind"] == kind and v["cmp"]]
        if not rows: continue
        print(f"\n=== {kind}: n={len(rows)} ===")
        for k in rows[0]["cmp"]:
            n = sum(1 for r in rows if r["cmp"][k])
            print(f"  {k:15s} {n}/{len(rows)}")
        # ตรวจจับข้อผิดพลาดที่ตั้งใจใส่ (22-25) และ Lane ของเอกสารปกติ
        err = [v for v in rows if GT[v["file"]]["expected_errors"]]
        clean = [v for v in rows if not GT[v["file"]]["expected_errors"]]
        print(f"  ใบที่มีข้อผิดพลาดตั้งใจ: n={len(err)} ถูกส่งเข้า Lane B/C = {sum(1 for v in err if v['pred']['lane'] != 'A')}")
        print(f"  ใบปกติ: n={len(clean)} Lane A = {sum(1 for v in clean if v['pred']['lane'] == 'A')}")

    print_kpi(out)
