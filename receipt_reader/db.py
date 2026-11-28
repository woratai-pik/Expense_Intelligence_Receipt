"""ฐานข้อมูลระบบเบิกค่าใช้จ่าย (SQLite) ผู้ใช้ คำขอเบิก และบันทึกเหตุการณ์ที่แก้/ลบไม่ได้
ตั้ง DB_PATH และ FILES_DIR ด้วยตัวแปรแวดล้อม (ค่าเริ่มต้นอยู่ในโฟลเดอร์ data/)
หมายเหตุ: ถ้าโฮสต์บนบริการที่ดิสก์ถูกล้างเมื่อรีสตาร์ท (เช่น Streamlit Community Cloud) ข้อมูลจะหาย ใช้ทดสอบเท่านั้น"""
import os, json, hmac, hashlib, sqlite3, secrets, datetime

DB_PATH = os.environ.get("DB_PATH", os.path.join(os.path.dirname(__file__), "..", "data", "app.db"))
FILES_DIR = os.environ.get("FILES_DIR", os.path.join(os.path.dirname(__file__), "..", "data", "files"))
ROLES = {"employee": "พนักงาน", "accounting": "ฝ่ายบัญชี", "admin": "ผู้ดูแลระบบ"}
STATUS_TH = {"submitted": "รอตรวจ", "approved": "อนุมัติแล้ว", "returned": "ส่งกลับให้แก้ไข", "rejected": "ปฏิเสธ"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, display_name TEXT NOT NULL, dept TEXT DEFAULT '',
  role TEXT NOT NULL, pw_hash TEXT NOT NULL, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS claims(id INTEGER PRIMARY KEY, code TEXT, user_id INTEGER NOT NULL, claimant TEXT, dept TEXT, created_at TEXT,
  filename TEXT, file_path TEXT, sha256 TEXT, seller_name TEXT, seller_tax_id TEXT, document_no TEXT, issue_date TEXT, category TEXT, purpose TEXT,
  claimed TEXT, receipt_total TEXT, vat TEXT, diff TEXT, sys_code TEXT, sys_label TEXT, flags TEXT, extracted TEXT,
  status TEXT DEFAULT 'submitted', reviewer TEXT, review_note TEXT, reviewed_at TEXT, dup_of TEXT);
CREATE TABLE IF NOT EXISTS claim_events(id INTEGER PRIMARY KEY, claim_id INTEGER NOT NULL, at TEXT, actor TEXT, action TEXT, note TEXT);
CREATE TRIGGER IF NOT EXISTS ev_no_update BEFORE UPDATE ON claim_events BEGIN SELECT RAISE(ABORT,'claim_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS ev_no_delete BEFORE DELETE ON claim_events BEGIN SELECT RAISE(ABORT,'claim_events is append-only'); END;
"""


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    os.makedirs(FILES_DIR, exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c


def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()
    return f"{salt}${h}"


def check_pw(pw, stored):
    try:
        salt, h = stored.split("$")
        return hmac.compare_digest(hash_pw(pw, salt).split("$")[1], h)
    except Exception:
        return False


def add_user(c, username, display_name, dept, role, password):
    assert role in ROLES
    c.execute("INSERT INTO users(username,display_name,dept,role,pw_hash) VALUES(?,?,?,?,?)", (username.strip().lower(), display_name, dept, role, hash_pw(password)))
    c.commit()


def seed(c):
    """สร้างผู้ใช้ครั้งแรก: DEMO_MODE=1 สร้างบัญชีตัวอย่าง ไม่งั้นสร้างแอดมินจาก ADMIN_PASSWORD (ถ้าไม่ตั้ง จะไม่สร้างอะไร)"""
    if c.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
        return
    if os.environ.get("DEMO_MODE", "1") == "1":
        pw = os.environ.get("DEMO_PASSWORD", "demo1234")
        add_user(c, "somchai", "สมชาย ใจดี", "ฝ่ายขาย", "employee", pw)
        add_user(c, "manee", "มานี มีสุข", "ฝ่ายการตลาด", "employee", pw)
        add_user(c, "wipa", "วิภา รักงาน", "ฝ่ายบัญชี", "accounting", pw)
        add_user(c, "admin", "ผู้ดูแลระบบ", "IT", "admin", pw)
    elif os.environ.get("ADMIN_PASSWORD"):
        add_user(c, "admin", "ผู้ดูแลระบบ", "IT", "admin", os.environ["ADMIN_PASSWORD"])


def login(c, username, password):
    u = c.execute("SELECT * FROM users WHERE username=? AND active=1", (username.strip().lower(),)).fetchone()
    if u and check_pw(password, u["pw_hash"]):
        return dict(u)
    return None


def log_event(c, claim_id, actor, action, note=""):
    c.execute("INSERT INTO claim_events(claim_id,at,actor,action,note) VALUES(?,?,?,?,?)", (claim_id, now(), actor, action, note))


def create_claim(c, user, data, file_bytes, filename, row, extracted, flags, dup_of):
    sha = hashlib.sha256(file_bytes).hexdigest()
    ext = os.path.splitext(filename)[1].lower()[:6]
    cur = c.execute("INSERT INTO claims(user_id,claimant,dept,created_at,filename,sha256,status) VALUES(?,?,?,?,?,?, 'submitted')",
                    (user["id"], user["display_name"], user["dept"], now(), filename, sha))
    cid = cur.lastrowid
    code = f"CL-{cid:04d}"
    path = os.path.join(FILES_DIR, f"{code}{ext}")
    with open(path, "wb") as f:
        f.write(file_bytes)
    c.execute("""UPDATE claims SET code=?,file_path=?,seller_name=?,seller_tax_id=?,document_no=?,issue_date=?,category=?,purpose=?,claimed=?,
                 receipt_total=?,vat=?,diff=?,sys_code=?,sys_label=?,flags=?,extracted=?,dup_of=? WHERE id=?""",
              (code, path, row["seller_name"], row["seller_tax_id"], row["document_no"], row["issue_date"], row["category"], row["purpose"], row["claimed"],
               row["receipt_total"], row["vat"], row["diff"], row["sys_code"], row["sys_label"], json.dumps(flags, ensure_ascii=False),
               json.dumps(extracted, ensure_ascii=False, default=str), dup_of, cid))
    log_event(c, cid, user["display_name"], "submitted", "ส่งคำขอเบิก")
    c.commit()
    return cid, code


def find_duplicate(c, sha, tin, docno, total):
    r = c.execute("SELECT code FROM claims WHERE sha256=? AND status NOT IN ('rejected','returned') LIMIT 1", (sha,)).fetchone()
    if r:
        return r["code"]
    if tin and docno and total:
        r = c.execute("SELECT code FROM claims WHERE seller_tax_id=? AND document_no=? AND receipt_total=? AND status NOT IN ('rejected','returned') LIMIT 1", (tin, docno, total)).fetchone()
        if r:
            return r["code"]
    return None


def decide(c, claim_id, reviewer, decision, note):
    assert decision in ("approved", "returned", "rejected")
    if decision != "approved" and not note.strip():
        raise ValueError("ต้องระบุเหตุผลเมื่อส่งกลับหรือปฏิเสธ")
    cur = c.execute("UPDATE claims SET status=?,reviewer=?,review_note=?,reviewed_at=? WHERE id=? AND status='submitted'", (decision, reviewer, note, now(), claim_id))
    if cur.rowcount == 0:
        raise ValueError("คำขอนี้ถูกดำเนินการไปแล้ว")
    log_event(c, claim_id, reviewer, decision, note)
    c.commit()


def resubmit(c, claim_id, user, category, purpose, claimed, note="", trip=None):
    """พนักงานแก้ไขคำขอที่ถูกส่งกลับ แล้วส่งให้ฝ่ายบัญชีตรวจใหม่ (เฉพาะคำขอของตัวเอง)"""
    if not category:
        raise ValueError("ต้องเลือกหมวดค่าใช้จ่าย")
    try:
        amt = float(str(claimed).replace(",", ""))
    except ValueError:
        raise ValueError("ยอดที่ขอเบิกไม่ถูกต้อง")
    if amt <= 0:
        raise ValueError("ยอดที่ขอเบิกต้องมากกว่า 0")
    r = c.execute("SELECT receipt_total FROM claims WHERE id=? AND user_id=? AND status='returned'", (claim_id, user["id"])).fetchone()
    if not r:
        raise ValueError("แก้ไขได้เฉพาะคำขอของตัวเองที่ถูกส่งกลับ")
    try:
        diff = f"{amt - float(r['receipt_total']):+.2f}"
    except (TypeError, ValueError):
        diff = ""
    c.execute("UPDATE claims SET category=?,purpose=?,claimed=?,diff=?,status='submitted',reviewer=NULL,review_note=NULL,reviewed_at=NULL WHERE id=?",
              (category, purpose, f"{amt:.2f}", diff, claim_id))
    if trip is not None:  # รายละเอียดเฉพาะหมวด (ต้นทาง/ปลายทาง, วันที่เข้าพัก/จังหวัด) เก็บใน extracted
        try:
            ex = json.loads(c.execute("SELECT extracted FROM claims WHERE id=?", (claim_id,)).fetchone()[0] or "{}")
        except Exception:
            ex = {}
        ex["trip"] = {k: v for k, v in trip.items() if v}
        c.execute("UPDATE claims SET extracted=? WHERE id=?", (json.dumps(ex, ensure_ascii=False, default=str), claim_id))
    log_event(c, claim_id, user["display_name"], "resubmitted", note or "แก้ไขและส่งใหม่")
    c.commit()
