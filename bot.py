
import sqlite3
import re
import random
import pandas as pd
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
    ConversationHandler
)

TOKEN = "7539022476:AAHz6HEujuVoyOyDIk50fqCN5mtjcyKHUwk"
ADMIN_ID = 1695959688

DB = sqlite3.connect("database.db", check_same_thread=False)
CURSOR = DB.cursor()

CURSOR.execute("""
CREATE TABLE IF NOT EXISTS orders(
id INTEGER PRIMARY KEY AUTOINCREMENT,
order_name TEXT,
rate INTEGER
)
""")

CURSOR.execute("""
CREATE TABLE IF NOT EXISTS submissions(
id INTEGER PRIMARY KEY AUTOINCREMENT,
order_id INTEGER,
seller_id INTEGER,
username TEXT,
quantity REAL,
amount INTEGER,
video_file_id TEXT,
bill_text TEXT
)
""")

CURSOR.execute("""
CREATE TABLE IF NOT EXISTS sellers(
seller_id INTEGER PRIMARY KEY,
username TEXT,
completed INTEGER DEFAULT 0,
fraud INTEGER DEFAULT 0
)
""")

DB.commit()

SUBMIT_QTY, SUBMIT_BILL, SUBMIT_VIDEO = range(3)

def parse_bill(text):
    rate = re.search(r"Rate\s*:\s*(\d+)", text)
    quantity = re.search(r"Quantity\s*:\s*([\d.]+)", text)
    amount = re.search(r"Amount\s*:\s*(\d+)", text)

    if rate and quantity and amount:
        return int(rate.group(1)), float(quantity.group(1)), int(amount.group(1))
    return None


async def create_order(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    name = context.args[0]
    rate = int(context.args[1])

    CURSOR.execute(
        "INSERT INTO orders(order_name,rate) VALUES(?,?)",
        (name, rate)
    )
    DB.commit()

    order_id = CURSOR.lastrowid

    await update.message.reply_text(
        f"Order created\nID: {order_id}\nRate: {rate}"
    )


async def start_submit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    order_id = context.args[0]
    context.user_data["order_id"] = order_id

    await update.message.reply_text("Send quantity (in million)")
    return SUBMIT_QTY


async def receive_qty(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["quantity"] = float(update.message.text)
    await update.message.reply_text("Send bill text")
    return SUBMIT_BILL


async def receive_bill(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bill = update.message.text
    context.user_data["bill"] = bill

    await update.message.reply_text("Send video proof")
    return SUBMIT_VIDEO


async def receive_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    video = update.message.video
    video_id = video.file_id

    order_id = context.user_data["order_id"]
    bill = context.user_data["bill"]

    parsed = parse_bill(bill)

    if not parsed:
        await update.message.reply_text("Bill format invalid")
        return ConversationHandler.END

    rate, bill_qty, amount = parsed

    CURSOR.execute("SELECT rate FROM orders WHERE id=?", (order_id,))
    db_rate = CURSOR.fetchone()[0]

    fraud = False

    if amount != db_rate * bill_qty:
        fraud = True

    CURSOR.execute(
        "SELECT id FROM submissions WHERE video_file_id=?",
        (video_id,)
    )

    duplicate = CURSOR.fetchone()

    if duplicate:
        await update.message.reply_text("⚠ Duplicate video detected")

    CURSOR.execute(
        """INSERT INTO submissions
        (order_id,seller_id,username,quantity,amount,video_file_id,bill_text)
        VALUES(?,?,?,?,?,?,?)""",
        (
            order_id,
            update.effective_user.id,
            update.effective_user.username,
            bill_qty,
            amount,
            video_id,
            bill
        )
    )

    DB.commit()

    if fraud:
        CURSOR.execute(
            "INSERT OR IGNORE INTO sellers(seller_id,username) VALUES(?,?)",
            (update.effective_user.id, update.effective_user.username)
        )
        CURSOR.execute(
            "UPDATE sellers SET fraud=fraud+1 WHERE seller_id=?",
            (update.effective_user.id,)
        )
        DB.commit()

    await update.message.reply_text("Submission recorded")
    return ConversationHandler.END


async def summary(update: Update, context: ContextTypes.DEFAULT_TYPE):
    order_id = context.args[0]

    CURSOR.execute(
        "SELECT SUM(quantity),SUM(amount),COUNT(*) FROM submissions WHERE order_id=?",
        (order_id,)
    )

    result = CURSOR.fetchone()
    qty = result[0] or 0
    amt = result[1] or 0
    sellers = result[2] or 0

    await update.message.reply_text(
        f"Order {order_id}\n\nSellers: {sellers}\nQuantity: {qty}M\nAmount: ₹{amt}"
    )


async def audit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    order_id = context.args[0]

    CURSOR.execute(
        "SELECT username FROM submissions WHERE order_id=?",
        (order_id,)
    )

    sellers = [x[0] for x in CURSOR.fetchall()]

    if not sellers:
        await update.message.reply_text("No submissions yet.")
        return

    sample = random.sample(sellers, min(10, len(sellers)))

    await update.message.reply_text(
        "Audit these sellers:\n" + "\n".join(sellers)
    )


async def export(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    order_id = context.args[0]

    df = pd.read_sql_query(
        f"SELECT username,quantity,amount FROM submissions WHERE order_id={order_id}",
        DB
    )

    file = f"order_{order_id}.csv"

    df.to_csv(file, index=False)

    await update.message.reply_document(open(file, "rb"))


async def leaderboard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    CURSOR.execute("""
    SELECT username,completed,fraud
    FROM sellers
    ORDER BY completed DESC
    LIMIT 10
    """)

    rows = CURSOR.fetchall()

    msg = "Seller Leaderboard\n\n"

    for r in rows:
        msg += f"{r[0]} | completed {r[1]} | fraud {r[2]}\n"

    await update.message.reply_text(msg)


app = ApplicationBuilder().token(TOKEN).build()

submit_handler = ConversationHandler(
    entry_points=[CommandHandler("submit", start_submit)],
    states={
        SUBMIT_QTY: [MessageHandler(filters.TEXT, receive_qty)],
        SUBMIT_BILL: [MessageHandler(filters.TEXT, receive_bill)],
        SUBMIT_VIDEO: [MessageHandler(filters.VIDEO, receive_video)],
    },
    fallbacks=[]
)

app.add_handler(CommandHandler("createorder", create_order))
app.add_handler(CommandHandler("summary", summary))
app.add_handler(CommandHandler("audit", audit))
app.add_handler(CommandHandler("export", export))
app.add_handler(CommandHandler("leaderboard", leaderboard))
app.add_handler(submit_handler)

print("Bot running...")
app.run_polling()
