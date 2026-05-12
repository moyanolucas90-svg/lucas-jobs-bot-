import os
import logging
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

from job_searcher import search_jobs, filter_jobs, format_job, calculate_match
from profile import PROFILE

load_dotenv()

logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
SEARCH_MODE = os.getenv("SEARCH_MODE", "latam")
ALLOWED_USER_IDS = os.getenv("ALLOWED_USER_IDS", "")


def is_allowed(user_id: int) -> bool:
    if not ALLOWED_USER_IDS:
        return True
    return str(user_id) in ALLOWED_USER_IDS.split(",")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        await update.message.reply_text("❌ No tenés permiso para usar este bot.")
        return

    await update.message.reply_text(
        "👋 *LucasJobsBot activo*\n\n"
        "Buscá trabajos remotos en LinkedIn al instante:\n\n"
        "`/buscar` — con tu perfil guardado\n"
        "`/buscar system administrator` — búsqueda personalizada\n"
        "`/buscar help desk`",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔍 Buscar trabajos remotos", callback_data="search_jobs")]
        ]),
    )


async def cmd_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        await update.message.reply_text("❌ No tenés permiso.")
        return

    query_text = " ".join(context.args) if context.args else ""

    if query_text:
        context.user_data["manual_query"] = query_text
        msg = f"🔍 Buscando: *{query_text}*"
    else:
        context.user_data.pop("manual_query", None)
        skills_preview = ", ".join(PROFILE["skills"][:6])
        msg = f"🔍 Buscando con tu perfil:\n{skills_preview}..."

    await update.message.reply_text(
        msg,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔍 Buscar ahora", callback_data="search_jobs")]
        ]),
    )


async def handle_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if not is_allowed(query.from_user.id):
        await query.edit_message_text("❌ No tenés permiso.")
        return

    cv_data = dict(PROFILE)
    manual_query = context.user_data.get("manual_query")
    if manual_query:
        cv_data["manual_query"] = manual_query

    await query.edit_message_text("🔍 Buscando en LinkedIn... hasta 1 minuto ⏳")

    try:
        jobs = search_jobs(cv_data, mode=SEARCH_MODE, max_results=40)
        jobs = filter_jobs(jobs)

        if not jobs:
            await query.edit_message_text(
                "😔 No encontré trabajos que cumplan las condiciones.\n\n"
                "Probá con otros términos:\n"
                "`/buscar system administrator`\n"
                "`/buscar it support`\n"
                "`/buscar help desk`\n\n"
                "Se filtran automáticamente: portugués, híbrido, presencial.",
                parse_mode="Markdown",
            )
            return

        scored = [(calculate_match(job, cv_data), job) for job in jobs]
        scored.sort(key=lambda x: x[0]["score"], reverse=True)

        chunks = []
        current = "📋 *Resultados:*\n\n"

        for match, job in scored[:12]:
            job_text = f"{format_job(job, match)}\n\n"
            if len(current) + len(job_text) > 4000:
                chunks.append(current)
                current = job_text
            else:
                current += job_text

        if current:
            chunks.append(current)

        for chunk in chunks:
            await query.message.reply_text(chunk, parse_mode="Markdown", disable_web_page_preview=True)

        shown = min(len(jobs), 12)
        msg = f"✅ {shown} trabajos encontrados (solo remoto, sin portugués, sin híbrido)"

        await query.message.reply_text(
            msg,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔍 Buscar de nuevo", callback_data="search_jobs")]
            ]),
        )

    except Exception as e:
        logger.error(f"Error searching jobs: {e}")
        await query.edit_message_text("❌ Error al buscar. Verificá el token de Apify.")


def main():
    if not TELEGRAM_TOKEN:
        raise ValueError("TELEGRAM_TOKEN no configurado")

    app = Application.builder().token(TELEGRAM_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("buscar", cmd_search))
    app.add_handler(CallbackQueryHandler(handle_search, pattern="^search_jobs$"))

    logger.info("Bot iniciado...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
