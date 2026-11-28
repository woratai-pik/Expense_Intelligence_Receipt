"""ฝ่ายบัญชี: ดูคำขอเบิกทั้งหมด กรอง ตรวจ อนุมัติ/ส่งกลับ/ปฏิเสธ ส่งออก CSV"""
import io, csv, json, os
import streamlit as st
from receipt_reader import claim, db
import ui

ss = st.session_state


def _flags(r):
    f = []
    try:
        f = json.loads(r["flags"] or "[]")
    except Exception:
        pass
    return f


def _ex(r):
    try:
        return json.loads(r["extracted"] or "{}")
    except Exception:
        return {}


def _pct(vals, p):
    v = sorted(vals)
    return v[min(len(v) - 1, int(round(p * (len(v) - 1))))] if v else None


def kpi_panel(rows):
    """KPI จากการใช้งานจริงในระบบ (ตามเอกสาร A1) ทุกตัวระบุ n ตัวที่ไม่มีข้อมูลแสดงว่าไม่ได้วัด ไม่เดา"""
    with st.expander("ตัวชี้วัด (KPI) จากการใช้งานจริง"):
        exs = [(r, _ex(r)) for r in rows]
        witho = [(r, e) for r, e in exs if e.get("outcome")]
        dec = [r for r in rows if r["status"] in ("approved", "rejected", "returned")]
        out = [e["outcome"]["overall"] for r, e in witho]
        n = len(witho)
        st.caption("ผลระบบ = PASS / REVIEW / FAIL ตามกฎ R1–R7, C1, S1 ส่วนการตัดสินสุดท้ายเป็นของฝ่ายบัญชี")
        a = st.columns(4)
        a[0].metric("ผลระบบ PASS", f"{out.count('PASS')}", help=f"n={n}")
        a[1].metric("REVIEW", f"{out.count('REVIEW')}")
        a[2].metric("FAIL", f"{out.count('FAIL')}")
        a[3].metric("ต้นทุนต่อเอกสาร", "0 บาท")
        # False acceptance / rejection เทียบกับการตัดสินของฝ่ายบัญชี (อนุมัติ = ใบถูก, ปฏิเสธ = ใบผิด; ส่งกลับไม่นับ เพราะยังไม่ใช่ข้อสรุป)
        ap = [(r, e) for r, e in witho if r["status"] == "approved"]
        rj = [(r, e) for r, e in witho if r["status"] == "rejected"]
        fa = sum(1 for r, e in rj if e["outcome"]["overall"] == "PASS")
        fr = sum(1 for r, e in ap if e["outcome"]["overall"] != "PASS")
        b = st.columns(4)
        b[0].metric("False acceptance (เป้า ≤2%)", f"{100 * fa / len(rj):.1f}%" if rj else "—", help=f"ใบที่ฝ่ายบัญชีปฏิเสธแต่ระบบให้ PASS · n={len(rj)}")
        b[1].metric("False rejection (เป้า ≤15%)", f"{100 * fr / len(ap):.1f}%" if ap else "—", help=f"ใบที่ฝ่ายบัญชีอนุมัติแต่ระบบไม่ให้ PASS · n={len(ap)}")
        ed = [len(e.get("edited_fields", [])) for r, e in exs if "edited_fields" in e]
        b[2].metric("ช่องที่พิมพ์แก้เองต่อใบ (เป้า ≤1)", f"{sum(ed) / len(ed):.2f}" if ed else "—", help=f"n={len(ed)}")
        tt = [e["elapsed_s"] for r, e in exs if e.get("elapsed_s")]
        b[3].metric("เวลาประมวลผล P50 / P95 (เป้า P95 ≤15 วิ)", f"{_pct(tt, .5):.1f} / {_pct(tt, .95):.1f} วิ" if tt else "—", help=f"n={len(tt)}")
        import datetime as _dt
        rv = []
        for r in dec:
            try:
                f = "%Y-%m-%d %H:%M:%S"
                rv.append((_dt.datetime.strptime(r["reviewed_at"], f) - _dt.datetime.strptime(r["created_at"], f)).total_seconds() / 3600)
            except Exception:
                pass
        c = st.columns(3)
        c[0].metric("ส่งกลับให้แก้ (NEED_CORRECTION)", sum(1 for r in rows if r["status"] == "returned"))
        c[1].metric("เวลาตั้งแต่ส่งถึงตัดสิน (ชม. P50)", f"{_pct(rv, .5):.1f}" if rv else "—", help=f"n={len(rv)} (ไม่ใช่เวลาที่ใช้ตรวจจริงต่อใบ ซึ่งต้องจับเวลาผู้ตรวจ)")
        dup = sum(1 for r in rows if r.get("dup_of"))
        c[2].metric("แจ้งซ้ำ (R5)", dup)
        st.caption("Duplicate recall, Category accuracy และ Buyer Tax ID ต้องมีชุดทดสอบที่ label ไว้ ใช้ eval.py วัด · เวลาตรวจต่อใบ (≤30 วิ) ต้องจับเวลาผู้ทดสอบ จึงยังไม่แสดงตัวเลข")


def render():
    user = ss["user"]
    if user["role"] not in ("accounting", "admin"):
        st.error("ไม่มีสิทธิ์เข้าหน้านี้"); st.stop()
    ui.setup("รายการเบิกทั้งหมด สำหรับฝ่ายบัญชี")
    c = db.connect()
    rows = [dict(r) for r in c.execute("SELECT * FROM claims ORDER BY id DESC").fetchall()]
    pend = [r for r in rows if r["status"] == "submitted"]
    k = st.columns(4)
    k[0].metric("รอตรวจ", len(pend))
    k[1].metric("มีธงเตือน", sum(1 for r in pend if r["sys_code"] != "READY"))
    k[2].metric("อนุมัติแล้ว", sum(1 for r in rows if r["status"] == "approved"))
    k[3].metric("ยอดรอตรวจรวม (บาท)", f"{sum(float(r['claimed'] or 0) for r in pend):,.2f}")

    kpi_panel(rows)
    with st.container(border=True):
        f1, f2, f3 = st.columns([2, 1, 1])
        q = f1.text_input("ค้นหาชื่อพนักงาน/ผู้ขาย/เลขที่")
        stt = f2.selectbox("สถานะ", ["ทั้งหมด"] + list(db.STATUS_TH.values()), index=1)
        cats = sorted({r["category"] for r in rows if r["category"]})
        cat = f3.selectbox("หมวด", ["ทั้งหมด"] + cats)
        sel = [r for r in rows if (stt == "ทั้งหมด" or db.STATUS_TH[r["status"]] == stt) and (cat == "ทั้งหมด" or r["category"] == cat)
               and (not q or q.lower() in " ".join(str(r[x] or "") for x in ("claimant", "seller_name", "code", "document_no")).lower())]
        if not sel:
            st.info("ไม่พบรายการ")
        else:
            ev = st.dataframe([{"เลขที่": r["code"], "ผู้ขอเบิก": r["claimant"], "หน่วยงาน": r["dept"], "ผู้ขาย": r["seller_name"], "หมวด": r["category"],
                                "ยอดที่ขอ": r["claimed"], "ยอดในใบ": r["receipt_total"], "ธงเตือน": "; ".join(_flags(r))[:80] if r["sys_code"] != "READY" else "",
                                "สถานะ": db.STATUS_TH[r["status"]]} for r in sel], width="stretch", hide_index=True, on_select="rerun", selection_mode="single-row")
            buf = io.StringIO(); w = csv.writer(buf)
            w.writerow(["เลขที่", "ผู้ขอเบิก", "หน่วยงาน", "ผู้ขาย", "เลขที่เอกสาร", "วันที่", "หมวด", "ยอดที่ขอ", "ยอดในใบ", "สถานะ", "ผู้ตรวจ", "เหตุผล"])
            for r in sel:
                w.writerow([r["code"], r["claimant"], r["dept"], r["seller_name"], r["document_no"], r["issue_date"], r["category"], r["claimed"], r["receipt_total"],
                            db.STATUS_TH[r["status"]], r["reviewer"] or "", r["review_note"] or ""])
            st.download_button("ส่งออก CSV (ตามตัวกรอง)", "﻿" + buf.getvalue(), "claims.csv", "text/csv")
    chosen = ev.selection.rows[0] if sel and ev.selection.rows else None
    if chosen is None:
        st.caption("คลิกที่แถวในตารางเพื่อเปิดตรวจคำขอ")
        c.close(); return
    r = sel[chosen]
    st.divider()
    st.subheader(f"ตรวจคำขอ {r['code']}  ·  {db.STATUS_TH[r['status']]}")
    left, right = st.columns([1, 1.3], gap="large")
    with left:
        p = r["file_path"]
        if p and os.path.exists(p):
            if p.lower().endswith(".pdf"):
                st.info("ไฟล์ PDF"); st.download_button("ดาวน์โหลดต้นฉบับ", open(p, "rb").read(), r["filename"])
            else:
                st.image(open(p, "rb").read(), width="stretch")
        else:
            st.warning("ไม่พบไฟล์ต้นฉบับ")
    with right:
        st.table({"รายการ": ["ผู้ขอเบิก", "วันที่ส่ง", "ผู้ขาย (เลขผู้เสียภาษี)", "เลขที่เอกสาร / วันที่", "หมวด / วัตถุประสงค์", "ยอดที่ขอเบิก", "ยอดรวมในใบเสร็จ", "ผลต่าง", "VAT"],
                  "ข้อมูล": [f"{r['claimant']} · {r['dept']}", r["created_at"][:16], f"{r['seller_name']} ({r['seller_tax_id'] or '-'})", f"{r['document_no']} / {r['issue_date']}",
                             " · ".join(x for x in (r["category"], claim.trip_text(_ex(r).get("trip")), r["purpose"] or "-") if x), r["claimed"], r["receipt_total"], r["diff"], r["vat"] or "-"]})
        fl = _flags(r)
        if r["sys_code"] == "READY":
            st.success("ระบบตรวจอัตโนมัติ: ยอดตรง ไม่พบธงเตือน (ยังต้องให้คนตัดสินใจ)")
        else:
            st.warning(f"ระบบตรวจอัตโนมัติ: {r['sys_label']}")
            for x in fl:
                st.write("• " + x)
        oc = _ex(r).get("outcome")
        if oc:
            ico = {"PASS": "✅", "REVIEW": "🟡", "FAIL": "❌", "NOT_APPLICABLE": "➖"}
            with st.expander(f"ผลตรวจรายกฎ: {oc['overall']}", expanded=oc["overall"] != "PASS"):
                st.dataframe([{"กฎ": x["rule"], "ตรวจอะไร": x["name"], "ผล": f"{ico[x['outcome']]} {x['outcome']}", "เหตุผล": x["reason"]} for x in oc["rules"]], hide_index=True, width="stretch")
        if r["status"] == "submitted":
            note = st.text_area("เหตุผล/หมายเหตุ (จำเป็นเมื่อส่งกลับหรือปฏิเสธ)", key=f"note-{r['id']}")
            b = st.columns(3)
            for col, dec, lab, typ in ((b[0], "approved", "อนุมัติ", "primary"), (b[1], "returned", "ส่งกลับให้แก้ไข", "secondary"), (b[2], "rejected", "ปฏิเสธ", "secondary")):
                if col.button(lab, type=typ, key=f"{dec}-{r['id']}", width="stretch"):
                    try:
                        db.decide(c, r["id"], user["display_name"], dec, note); st.rerun()
                    except ValueError as e:
                        st.error(str(e))
        else:
            st.info(f"{db.STATUS_TH[r['status']]} โดย {r['reviewer']} เมื่อ {r['reviewed_at']}" + (f" · เหตุผล: {r['review_note']}" if r["review_note"] else ""))
        st.markdown("**ประวัติการดำเนินการ** (แก้ไขหรือลบย้อนหลังไม่ได้)")
        for e in c.execute("SELECT * FROM claim_events WHERE claim_id=? ORDER BY id", (r["id"],)).fetchall():
            st.write(f"`{e['at']}` {e['actor']}: {e['action']}" + (f" — {e['note']}" if e["note"] else ""))
    c.close()
