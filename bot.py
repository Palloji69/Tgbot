
import sqlite3, re, os, time
import pandas as pd
from datetime import datetime, timedelta

from telegram import Update
from telegram.ext import ApplicationBuilder, MessageHandler, CommandHandler, filters, ContextTypes

TOKEN = "7539022476:AAHz6HEujuVoyOyDIk50fqCN5mtjcyKHUwk"
ADMIN_ID = 1695959688

DB = sqlite3.connect("database.db", check_same_thread=False)
CURSOR = DB.cursor()

CURSOR.execute("""
CREATE TABLE IF NOT EXISTS orders(
id INTEGER PRIMARY KEY AUTOINCREMENT,
order_name TEXT,
rate INTEGER,
quantity REAL,
amount INTEGER,
start_time INTEGER
)
""")

CURSOR.execute("""
CREATE TABLE IF NOT EXISTS submissions(
id INTEGER PRIMARY KEY AUTOINCREMENT,
serial INTEGER,
username TEXT,
order_name TEXT,
rate INTEGER,
quantity REAL,
amount INTEGER,
upi TEXT,
video_count INTEGER DEFAULT 0,
bill_time INTEGER,
UNIQUE(username,order_name)
)
""")

DB.commit()

BILL_FORMAT = """Send bill in this format:

Order name:
Rate:
Quantity:
Amount:
UPI:
"""

def parse_bill(text):

    order = re.search(r"Order name\s*:\s*(.*)", text)
    rate = re.search(r"Rate\s*:\s*(\d+)", text)
    qty = re.search(r"Quantity\s*:\s*([\d.]+)", text)
    amount = re.search(r"Amount\s*:\s*(\d+)", text)
    upi = re.search(r"UPI\s*:\s*(.*)", text)

    if order and rate and qty and amount:
        return {
            "order": order.group(1).strip(),
            "rate": int(rate.group(1)),
            "quantity": float(qty.group(1)),
            "amount": int(amount.group(1)),
            "upi": upi.group(1).strip() if upi else ""
        }
    return None


def order_active(order_name):

    CURSOR.execute("SELECT start_time FROM orders WHERE order_name=?", (order_name,))
    row = CURSOR.fetchone()

    if not row:
        return False

    start = row[0]

    return time.time() - start < 5*3600


async def newbill(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if update.effective_user.id != ADMIN_ID:
        return

    if not context.args:
        await update.message.reply_text(BILL_FORMAT)
        return

    parsed = parse_bill(" ".join(context.args))

    if not parsed:
        await update.message.reply_text(BILL_FORMAT)
        return

    CURSOR.execute(
        "INSERT INTO orders(order_name,rate,quantity,amount,start_time) VALUES(?,?,?,?,?)",
        (parsed["order"], parsed["rate"], parsed["quantity"], parsed["amount"], int(time.time()))
    )

    DB.commit()

    await update.message.reply_text("new bill added")


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):

    username = update.effective_user.username

    if not username:
        await update.message.reply_text("Please set a Telegram username before submitting.")
        return

    parsed = parse_bill(update.message.text)

    if not parsed:
        await update.message.reply_text(BILL_FORMAT)
        return

    order = parsed["order"]

    if not order_active(order):
        await update.message.reply_text("time has expired for sending proof please contact admin")
        return

    CURSOR.execute("SELECT id FROM submissions WHERE username=? AND order_name=?", (username,order))
    if CURSOR.fetchone():
        await update.message.reply_text("you have already submitted bill")
        return

    CURSOR.execute("SELECT MAX(serial) FROM submissions")
    last=CURSOR.fetchone()[0]
    serial=1 if last is None else last+1

    CURSOR.execute("""
    INSERT INTO submissions
    (serial,username,order_name,rate,quantity,amount,upi,bill_time)
    VALUES(?,?,?,?,?,?,?,?)
    """,(
        serial,
        username,
        parsed["order"],
        parsed["rate"],
        parsed["quantity"],
        parsed["amount"],
        parsed["upi"],
        int(time.time())
    ))

    DB.commit()

    await update.message.reply_text("response collected, now send video proof")


async def handle_video(update: Update, context: ContextTypes.DEFAULT_TYPE):

    username = update.effective_user.username

    CURSOR.execute("SELECT order_name,video_count FROM submissions WHERE username=? ORDER BY id DESC LIMIT 1",(username,))
    row = CURSOR.fetchone()

    if not row:
        return

    order = row[0]

    if not order_active(order):
        await update.message.reply_text("time has expired for sending proof please contact admin")
        return

    CURSOR.execute(
        "UPDATE submissions SET video_count=video_count+1 WHERE username=? AND order_name=?",
        (username,order)
    )

    DB.commit()

    await update.message.reply_text("thankyou for submitting your bill request")


async def dashboard(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if update.effective_user.id != ADMIN_ID:
        return

    CURSOR.execute("SELECT COUNT(*),SUM(amount) FROM submissions WHERE video_count>0")
    valid=CURSOR.fetchone()

    CURSOR.execute("SELECT COUNT(*),SUM(amount) FROM submissions WHERE video_count=0")
    incomplete=CURSOR.fetchone()

    await update.message.reply_text(
        f"Dashboard\n\nComplete entries: {valid[0]} | ₹{valid[1]}\nIncomplete entries: {incomplete[0]} | ₹{incomplete[1]}"
    )


async def final_report(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if update.effective_user.id != ADMIN_ID:
        return

    CURSOR.execute("SELECT serial,username,order_name,rate,quantity,amount,upi,video_count FROM submissions ORDER BY serial ASC")
    rows = CURSOR.fetchall()

    df = pd.DataFrame(rows, columns=["SR","TG Username","Order Name","Rate","Quantity","Amount","UPI","Video Count"])

    file="final_bill.xlsx"
    df.to_excel(file,index=False)

    await update.message.reply_document(open(file,"rb"))


async def owner_commands(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if update.effective_user.id != ADMIN_ID:
        return

    await update.message.reply_text("""Owner Commands

/newbill → create new order bill
/dashboard → show stats
/final → download excel
/ownercommands → show commands
""")


app = ApplicationBuilder().token(TOKEN).build()

app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
app.add_handler(MessageHandler(filters.VIDEO, handle_video))

app.add_handler(CommandHandler("newbill", newbill))
app.add_handler(CommandHandler("dashboard", dashboard))
app.add_handler(CommandHandler("final", final_report))
app.add_handler(CommandHandler("ownercommands", owner_commands))

print("Bot running")
app.run_polling()
