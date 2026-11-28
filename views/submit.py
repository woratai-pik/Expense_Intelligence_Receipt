"""พนักงาน: อัปโหลดใบเสร็จ → ระบบอ่านและเทียบยอด → ยืนยัน → ส่งคำขอถึงฝ่ายบัญชี"""
import os, hashlib, tempfile
from decimal import Decimal
import streamlit as st
from receipt_reader import pipeline, claim, db, outcome
import ui

TYPE_TH = {"full_tax_invoice": "ใบกำกับภาษีเต็มรูป", "abbreviated_tax_invoice": "ใบกำกับภาษีอย่างย่อ", "receipt": "ใบเสร็จรับเงิน",
           "debit_credit_note": "ใบเพิ่มหนี้/ลดหนี้", None: "ไม่ทราบชนิด"}
EDIT_FIELDS = [("seller_name", "ชื่อผู้ขาย/ร้านค้า"), ("seller_tax_id", "เลขผู้เสียภาษีผู้ขาย"), ("document_no", "เลขที่เอกสาร"),
               ("issue_date", "วันที่ (ค.ศ. YYYY-MM-DD)"), ("subtotal", "ยอดก่อน VAT"), ("vat_amount", "VAT"), ("total_amount", "ยอดรวมสุทธิในใบเสร็จ")]
CHECK = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#6F8DA8" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M8 12.5l3 3 5-6"/></svg>'
PREPARE = ["ใบเสร็จรับเงิน หรือใบกำกับภาษีฉบับจริง (ไฟล์ภาพหรือ PDF)", "ภาพคมชัด เห็นครบทั้งใบ ไม่เบลอ ไม่มีเงาหรือนิ้วมือบังตัวเลข",
           "ยอดเงินที่ต้องการเบิก", "หมวดค่าใช้จ่ายและวัตถุประสงค์ (เบิกค่าอะไร)"]
ss = st.session_state


def steps(active):
    names = ["เตรียมเอกสาร", "อัปโหลด", "ตรวจเทียบยอด", "ส่งบัญชี"]
    li = "".join(f'<li class="{"on" if i == active else "done" if i < active else ""}"><b>{"✓" if i < active else i}</b>{n}</li>' for i, n in enumerate(names, 1))
    st.markdown(f'<ol class="steps">{li}</ol>', unsafe_allow_html=True)


@st.dialog("เอกสารไม่สมบูรณ์ กรุณาอัปโหลดใหม่")
def unreadable_dialog(bad):
    st.markdown("ระบบอ่านไฟล์ต่อไปนี้ไม่ชัดพอที่จะตรวจยอดเงินได้")
    for name, reasons in bad:
        st.markdown(f"**{name}**")
        st.markdown("\n".join(f"- {r}" for r in reasons))
    st.info("**วิธีแก้:** ถ่ายใหม่ในที่สว่าง วางใบเสร็จบนพื้นเรียบ ให้เห็นครบทั้งใบ แล้วอัปโหลดอีกครั้ง")
    c1, c2 = st.columns(2)
    if c1.button("อัปโหลดไฟล์ใหม่", type="primary", width="stretch"):
        ss["uploader_key"] = ss.get("uploader_key", 0) + 1
        st.rerun()
    if c2.button("ปิด", width="stretch"):
        st.rerun()


def render():
    user = ss["user"]
    ui.setup()
    ss.setdefault("uploader_key", 0)
    ss.setdefault("res", {})
    ss.setdefault("sent", {})
    left0, right0 = st.columns([1, 1.4], gap="large")
    with left0.container(border=True):
        li = "".join(f"<li>{CHECK}<span>{t}</span></li>" for t in PREPARE)
        st.markdown(f'<h3 style="margin:0 0 .3rem">สิ่งที่ต้องเตรียม</h3><p style="color:#7F7368;font-size:.9rem;margin:0 0 .8rem">ตรวจให้ครบก่อนอัปโหลด จะช่วยให้ผ่านการตรวจรอบเดียว</p>'
                    f'<ul class="chk">{li}</ul><div class="tip"><b>เคล็ดลับการถ่ายภาพ:</b> วางใบเสร็จบนพื้นเรียบ ถ่ายในที่สว่าง ให้เห็นขอบทั้ง 4 ด้าน</div>', unsafe_allow_html=True)
    with right0.container(border=True):
        st.subheader("อัปโหลดใบเสร็จ")
        files = st.file_uploader("ลากไฟล์มาวาง หรือเลือกจากเครื่อง (PNG, JPG, PDF · เลือกได้หลายใบ)", type=["png", "jpg", "jpeg", "pdf", "webp", "bmp", "tif", "tiff"],
                                 accept_multiple_files=True, key=f"up-{ss['uploader_key']}")
        st.caption(f"ผู้เบิก: {user['display_name']}" + (f" · {user['dept']}" if user["dept"] else ""))
    steps(3 if files else 2)
    if not files:
        st.info("อัปโหลดรูปหรือ PDF ใบเสร็จเพื่อเริ่ม")
        return

    docs = []
    for f in files:
        data = f.getvalue(); h = hashlib.sha256(data).hexdigest()
        if h not in ss["res"]:
            with st.spinner(f"กำลังอ่าน {f.name} ..."):
                with tempfile.NamedTemporaryFile(suffix=os.path.splitext(f.name)[1], delete=False) as t:
                    t.write(data); p = t.name
                try:
                    ss["res"][h] = pipeline.analyze(p)
                except Exception as e:
                    ss["res"][h] = {"error": str(e)}
                finally:
                    os.unlink(p)
        docs.append((f, h, data, ss["res"][h]))

    badflag = lambda res: "error" in res or not res["quality"]["ok"]
    bad = [(f.name, ["อ่านไฟล์ไม่สำเร็จ: " + res["error"]] if "error" in res else res["quality"]["reasons"]) for f, h, d, res in docs if badflag(res)]
    bad_key = tuple(sorted(h for f, h, d, res in docs if badflag(res)))
    if bad and ss.get("dlg_shown") != bad_key:
        ss["dlg_shown"] = bad_key
        unreadable_dialog(bad)

    conn = db.connect()
    seen_hashes, seen_keys = set(), set()
    for idx, (f, h, data, res) in enumerate(docs, 1):
        kp = f"{idx}-{h[:10]}"
        st.divider()
        st.subheader(f"ใบที่ {idx}: {f.name}")
        if badflag(res):
            st.error("เอกสารไม่สมบูรณ์ กรุณาอัปโหลดใหม่ (ส่งคำขอไม่ได้)")
            for r in (["อ่านไฟล์ไม่สำเร็จ: " + res["error"]] if "error" in res else res["quality"]["reasons"]):
                st.write("• " + r)
            continue
        ex, F, conf = res["extracted"], res["extracted"]["fields"], res["field_confidence"]
        left, right = st.columns([1, 1.25])
        with left:
            if f.name.lower().endswith(".pdf"):
                st.info("PDF: แสดงเฉพาะผลที่อ่านได้ (เปิดไฟล์ต้นฉบับเทียบเอง)")
            else:
                st.image(data, width="stretch")
            st.caption(f"ชนิดที่ระบบเดา: {TYPE_TH.get(ex['doc_type'])}")
        with right:
            st.markdown("**1) ค่าที่อ่านได้จากใบเสร็จ (แก้ให้ตรงต้นฉบับได้)**")
            edits = {}
            for k, label in EDIT_FIELDS:
                v = F.get(k, {}).get("value", ""); c = conf.get(k)
                warn = "" if k in F else " ⚠ ไม่พบ"
                if k in F and c is not None and c < 60:
                    warn = f" ⚠ OCR มั่นใจต่ำ ({c:.0f})"
                edits[k] = st.text_input(label + warn, value=str(v), key=f"{kp}-{k}")
            ex2, val = claim.recheck(ex, edits)
            total = claim.parse_money(edits["total_amount"])
            st.markdown("**2) ข้อมูลการเบิก**")
            sug, why = claim.suggest_category(ex["line_items"], edits["seller_name"])
            cats = list(claim.categories()) + ["อื่น ๆ (ระบุในรายละเอียด)"]
            cat = st.selectbox("หมวดค่าใช้จ่าย (เบิกค่าอะไร) *", [""] + cats, index=(cats.index(sug) + 1) if sug else 0, key=f"{kp}-cat")
            if sug:
                st.caption(f"ระบบเสนอ: {sug} ({why}) — ต้องยืนยัน")
            trip = {}
            for xk, xl, kind in claim.extra_fields(cat):
                wk = f"{kp}-x-{xk}"
                if kind == "date":
                    d = st.date_input(xl + " *", value=None, key=wk, format="YYYY-MM-DD")
                    trip[xk] = d.isoformat() if d else ""
                elif kind == "province":
                    trip[xk] = st.selectbox(xl + " *", [""] + claim.PROVINCES, key=wk)
                else:
                    trip[xk] = st.text_input(xl + " *", key=wk).strip()
            purpose = st.text_input("รายละเอียด/วัตถุประสงค์การเบิก", key=f"{kp}-purpose")
            claimed = claim.parse_money(st.text_input("ยอดที่ขอเบิก (บาท) *", key=f"{kp}-claimed", placeholder="กรอกยอดที่ต้องการเบิก"))

        skey = (edits["seller_tax_id"], edits["document_no"], str(total))
        dup_here = h in seen_hashes or (all(skey) and skey in seen_keys)
        seen_hashes.add(h); seen_keys.add(skey)
        dup_db = db.find_duplicate(conn, h, edits["seller_tax_id"], edits["document_no"], f"{total:.2f}" if total is not None else "")
        confirmed = st.checkbox("ฉันตรวจค่าข้างบนเทียบกับต้นฉบับแล้ว", key=f"{kp}-ok")
        stt = claim.evaluate(claimed=claimed, total=total, val=val, claimant=user["display_name"], category=cat, confirmed=confirmed, duplicate=dup_here or bool(dup_db))

        st.markdown("**3) เทียบตัวเลข**")
        calc = claim.parse_money(ex2["fields"].get("calc_total", {}).get("value"))
        st.table({"รายการ": ["ยอดที่ขอเบิก", "ยอดรวมในใบเสร็จ", "ผลต่าง (เบิก − ใบเสร็จ)", "ยอดที่ระบบคำนวณจากใบเสร็จ", "VAT ในใบเสร็จ"],
                  "จำนวนเงิน (บาท)": [f"{claimed:,.2f}" if claimed is not None else "—", f"{total:,.2f}" if total is not None else "—",
                                      f"{stt['diff']:+,.2f}" if stt["diff"] is not None else "—", f"{calc:,.2f}" if calc is not None else "— (คำนวณไม่ได้)",
                                      edits["vat_amount"] or "ไม่ระบุในเอกสาร"]})
        (st.success if stt["code"] == "READY" else st.error if stt["code"] == "MISMATCH" else st.warning)(f"สถานะ: {stt['label']}")
        for r in stt["reasons"]:
            st.write("• " + r)
        if ex["line_items"]:
            with st.expander("รายการสินค้าที่อ่านได้"):
                st.dataframe(ex["line_items"], width="stretch")

        sent = ss["sent"].get(h)
        if sent:
            st.success(f"ส่งคำขอแล้ว: {sent}  (ดูสถานะได้ที่เมนู คำขอของฉัน)")
            continue
        if dup_db:
            st.error(f"ใบนี้เคยถูกส่งเบิกแล้ว ({dup_db}) ส่งซ้ำไม่ได้")
            continue
        miss_x = claim.missing_extra(cat, trip)
        can = bool(confirmed and cat and claimed is not None and total is not None and not dup_here and not miss_x)
        if not can:
            st.caption("ต้องเลือกหมวด กรอกยอดที่ขอเบิก และติ๊กยืนยันว่าตรวจกับต้นฉบับแล้ว จึงจะส่งคำขอได้")
            if cat and miss_x:
                st.caption("ต้องกรอกเพิ่มสำหรับหมวดนี้: " + ", ".join(miss_x))
        if st.button("ส่งคำขอถึงฝ่ายบัญชี", type="primary", key=f"{kp}-send", disabled=not can):
            row = {"seller_name": edits["seller_name"], "seller_tax_id": edits["seller_tax_id"], "document_no": edits["document_no"], "issue_date": edits["issue_date"],
                   "category": cat, "purpose": purpose, "claimed": f"{claimed:.2f}", "receipt_total": f"{total:.2f}", "vat": edits["vat_amount"],
                   "diff": f"{stt['diff']:.2f}" if stt["diff"] is not None else "", "sys_code": stt["code"], "sys_label": stt["label"]}
            ex2["outcome"] = outcome.assess(ex2, val, res.get("text", ""), duplicate=dup_here or bool(dup_db), category=cat)
            ex2["edited_fields"] = [k for k, _ in EDIT_FIELDS if str(edits[k]).strip() != str(F.get(k, {}).get("value", "")).strip()]
            ex2["elapsed_s"] = res.get("elapsed_s")
            ex2["trip"] = {k: v for k, v in trip.items() if v}
            _, code = db.create_claim(conn, user, None, data, f.name, row, ex2, stt["reasons"], None)
            ss["sent"][h] = code
            st.rerun()
    conn.close()
