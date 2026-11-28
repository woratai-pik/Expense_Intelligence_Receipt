"""ส่วนหน้าตาที่ใช้ร่วมกัน (CSS, หัวเว็บ, ป้ายสถานะ)"""
import streamlit as st

APP_NAME = "ระบบตรวจสอบใบกำกับภาษีสำหรับเบิกค่าใช้จ่ายพนักงาน"
ICON = '<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 3h12v18l-2.5-1.5L13 21l-2.5-1.5L8 21l-2-1.5z"/><path d="M9 8h6M9 12h6M9 16h3"/></svg>'
CSS = """
<style>
.block-container{max-width:1200px;padding-top:4.5rem;padding-bottom:3rem}
.app-hero{background:transparent;color:#49453C;border-bottom:1px solid #D9C7B9;padding:0 0 14px 0;display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin-bottom:16px}
.app-hero .ic{width:44px;height:44px;border-radius:10px;background:#6F8DA8;display:flex;align-items:center;justify-content:center;flex:none}
.app-hero h1{font-size:1.3rem;line-height:1.4;margin:0;padding:0;color:#49453C;font-weight:600}
.app-hero p{margin:0;font-size:.85rem;color:#7F7368}
.steps{display:flex;gap:10px 26px;flex-wrap:wrap;margin:0 0 14px 0;padding:0;list-style:none}
.steps li{display:flex;align-items:center;gap:8px;font-size:.95rem;color:#7F7368}
.steps li b{width:28px;height:28px;border-radius:50%;background:#E8DFD6;color:#7F7368;display:flex;align-items:center;justify-content:center;font-size:.85rem}
.steps li.on{color:#49453C;font-weight:600}.steps li.on b{background:#49453C;color:#fff}.steps li.done b{background:#D9C7B9;color:#49453C}
.chk{list-style:none;padding:0;margin:0}.chk li{display:flex;gap:10px;margin:0 0 .7rem 0;line-height:1.6}
.chk svg{flex:none;margin-top:3px}
.tip{background:#EFE8E0;border-radius:10px;padding:12px 14px;font-size:.9rem;line-height:1.6;margin-bottom:.4rem}
.chip{display:inline-block;padding:3px 12px;border-radius:99px;font-size:.8rem;font-weight:700;white-space:nowrap}
.chip.ok{background:#E8EFEA;color:#2F5E45}.chip.warn{background:#F3EBDA;color:#6E4F10}.chip.bad{background:#F4E3E0;color:#8F322B}
</style>
"""


def setup(subtitle="อัปโหลด ตรวจยอด เทียบตัวเลข ก่อนส่งต่อทีมบัญชี"):
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown(f'<div class="app-hero"><span class="ic">{ICON}</span><div><h1>{APP_NAME}</h1><p>{subtitle}</p></div></div>', unsafe_allow_html=True)


def chip(text, kind):
    return f'<span class="chip {kind}">{text}</span>'


STATUS_KIND = {"submitted": "warn", "approved": "ok", "returned": "bad", "rejected": "bad"}
