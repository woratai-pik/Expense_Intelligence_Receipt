"""ระบบตรวจสอบใบกำกับภาษีสำหรับเบิกค่าใช้จ่ายพนักงาน (หลายผู้ใช้: พนักงาน / ฝ่ายบัญชี / ผู้ดูแล)
รัน: streamlit run streamlit_app.py
ตั้งค่าด้วยตัวแปรแวดล้อม: DEMO_MODE (1=สร้างผู้ใช้ตัวอย่าง), ADMIN_PASSWORD, DB_PATH, FILES_DIR"""
import os, time
import streamlit as st
from receipt_reader import db
import ui

st.set_page_config(page_title=ui.APP_NAME, page_icon=":material/receipt_long:", layout="wide")
ss = st.session_state


@st.cache_resource
def _init():
    c = db.connect(); db.seed(c); c.close(); return True


_init()


def login_page():
    ui.setup("เข้าสู่ระบบด้วยบัญชีผู้ใช้ของคุณ")
    _, mid, _ = st.columns([1, 1.2, 1])
    with mid.container(border=True):
        st.subheader("เข้าสู่ระบบ")
        with st.form("login"):
            u = st.text_input("ชื่อผู้ใช้")
            p = st.text_input("รหัสผ่าน", type="password")
            ok = st.form_submit_button("เข้าสู่ระบบ", type="primary", width="stretch")
        if ok:
            if ss.get("fails", 0) >= 5:
                st.error("ลองผิดหลายครั้งเกินไป กรุณารอสักครู่แล้วรีเฟรชหน้า")
            else:
                c = db.connect(); user = db.login(c, u, p); c.close()
                if user:
                    user.pop("pw_hash", None); ss["user"] = user; ss["fails"] = 0; st.rerun()
                else:
                    ss["fails"] = ss.get("fails", 0) + 1; time.sleep(1); st.error("ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง")
        if os.environ.get("DEMO_MODE", "1") == "1":
            st.markdown('<div class="tip"><b>โหมดทดลอง:</b> ผู้ใช้ตัวอย่าง <code>somchai</code> และ <code>manee</code> (พนักงาน), <code>wipa</code> (ฝ่ายบัญชี), <code>admin</code> (ผู้ดูแล) รหัสผ่าน <code>demo1234</code><br>ใช้กับใบเสร็จตัวอย่างเท่านั้น ห้ามใช้ข้อมูลจริง</div>', unsafe_allow_html=True)


user = ss.get("user")
if not user:
    login_page(); st.stop()

from views import submit, my_claims, queue, users  # noqa: E402

pages = []
if user["role"] == "employee":
    pages = [st.Page(my_claims.render, title="คำขอของฉัน", icon=":material/list_alt:", url_path="my", default=True),
             st.Page(submit.render, title="ส่งคำขอใหม่", icon=":material/upload_file:", url_path="submit")]
else:
    pages = [st.Page(queue.render, title="รายการเบิก", icon=":material/fact_check:", url_path="queue", default=True)]
    if user["role"] == "admin":
        pages.append(st.Page(users.render, title="ผู้ใช้และสิทธิ์", icon=":material/group:", url_path="users"))
with st.sidebar:
    st.markdown(f"**{user['display_name']}**  \n{db.ROLES[user['role']]}" + (f" · {user['dept']}" if user["dept"] else ""))
    if st.button("ออกจากระบบ", width="stretch"):
        ss.clear(); st.rerun()
st.navigation(pages).run()
