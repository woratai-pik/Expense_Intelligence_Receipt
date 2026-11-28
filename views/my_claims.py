"""พนักงาน: ดูคำขอเบิกของตัวเองและสถานะ"""
import streamlit as st
from receipt_reader import db
import ui

ss = st.session_state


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
        st.warning(f"มี {len(ret)} คำขอถูกส่งกลับให้แก้ไข ดูเหตุผลในตาราง แล้วส่งคำขอใหม่ด้วยเอกสารที่ถูกต้อง")
