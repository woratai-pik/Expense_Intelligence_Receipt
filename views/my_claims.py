"""พนักงาน: ดูคำขอเบิกของตัวเองและสถานะ"""
import streamlit as st
from receipt_reader import db
import ui
from receipt_reader import claim

ss = st.session_state


@st.dialog("แก้ไขคำขอและส่งใหม่")
def edit_dialog(r):
    st.caption(f"{r['code']} · {r['seller_name']} · ยอดในใบเสร็จ {r['receipt_total']} บาท")
    cats = list(claim.categories()) + ["อื่น ๆ (ระบุในรายละเอียด)"]
    cat = st.selectbox("หมวดค่าใช้จ่าย *", [""] + cats, index=(cats.index(r["category"]) + 1) if r["category"] in cats else 0)
    import json, datetime
    try:
        old = json.loads(r["extracted"] or "{}").get("trip", {})
    except Exception:
        old = {}
    trip = {}
    for xk, xl, kind in claim.extra_fields(cat):
        if kind == "date":
            try:
                dv = datetime.date.fromisoformat(old.get(xk, ""))
            except ValueError:
                dv = None
            d = st.date_input(xl + " *", value=dv, key=f"x-{xk}", format="YYYY-MM-DD")
            trip[xk] = d.isoformat() if d else ""
        elif kind == "province":
            opts = [""] + claim.PROVINCES
            trip[xk] = st.selectbox(xl + " *", opts, index=opts.index(old.get(xk)) if old.get(xk) in opts else 0, key=f"x-{xk}")
        else:
            trip[xk] = st.text_input(xl + " *", value=old.get(xk, ""), key=f"x-{xk}").strip()
    purpose = st.text_input("รายละเอียด/วัตถุประสงค์การเบิก", value=r["purpose"] or "")
    claimed = st.text_input("ยอดที่ขอเบิก (บาท) *", value=r["claimed"] or "")
    note = st.text_area("ข้อความถึงฝ่ายบัญชี (ชี้แจงสิ่งที่แก้)", placeholder="เช่น ใบเสร็จถูกต้อง ตัวเลขตรงตามต้นฉบับ")
    st.caption("ถ้าไฟล์ใบเสร็จผิดทั้งใบ ให้ส่งคำขอใหม่จากเมนู ส่งคำขอใหม่ แทน")
    if st.button("ส่งให้ฝ่ายบัญชีตรวจใหม่", type="primary"):
        c = db.connect()
        try:
            mx = claim.missing_extra(cat, trip)
            if mx:
                raise ValueError("ต้องกรอกเพิ่มสำหรับหมวดนี้: " + ", ".join(mx))
            db.resubmit(c, r["id"], ss["user"], cat, purpose, claimed, note, trip=trip)
        except ValueError as e:
            st.error(str(e)); c.close(); return
        c.close()
        st.rerun()


def render():
    user = ss["user"]
    ui.setup("คำขอเบิกของฉัน")
    c = db.connect()
    rows = c.execute("SELECT * FROM claims WHERE user_id=? ORDER BY id DESC", (user["id"],)).fetchall()
    c.close()
    n = lambda s: sum(1 for r in rows if r["status"] == s)
    a, b, d = st.columns(3)
    a.metric("รอฝ่ายบัญชีตรวจ", n("submitted")); b.metric("ส่งกลับให้แก้ไข", n("returned")); d.metric("อนุมัติแล้ว", n("approved"))
    st.subheader("รายการ")
    if not rows:
        st.info("ยังไม่มีคำขอ กดเมนู ส่งคำขอใหม่ ด้านซ้ายเพื่อเริ่ม")
        return
    st.dataframe([{"เลขที่": r["code"], "วันที่ส่ง": r["created_at"][:16], "ผู้ขาย": r["seller_name"], "หมวด": r["category"], "ยอดที่ขอ (บาท)": r["claimed"],
                   "สถานะ": db.STATUS_TH[r["status"]], "เหตุผลจากฝ่ายบัญชี": r["review_note"] or ""} for r in rows], width="stretch", hide_index=True)
    ret = [r for r in rows if r["status"] == "returned"]
    if ret:
        st.warning(f"มี {len(ret)} คำขอถูกส่งกลับให้แก้ไข อ่านเหตุผลในตาราง แล้วกดแก้ไขและส่งใหม่ด้านล่าง")
        by_code = {r["code"]: dict(r) for r in ret}
        code = st.selectbox("เลือกคำขอที่จะแก้ไข", list(by_code), format_func=lambda k: f"{k} · {by_code[k]['seller_name']} · {by_code[k]['claimed']} บาท")
        pick = by_code[code]
        st.caption(f"เหตุผลจากฝ่ายบัญชี: {pick['review_note'] or '-'}")
        if st.button("แก้ไขและส่งใหม่", type="primary"):
            edit_dialog(pick)
