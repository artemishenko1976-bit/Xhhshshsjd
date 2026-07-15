# =============================================
# ЧАСТЬ 1: КОНФИГУРАЦИЯ
# =============================================

import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes
import sqlite3
import json
import os
from datetime import datetime, timedelta
import asyncio
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
import io

# ===== ТОКЕНЫ БОТОВ =====
ADMIN_TOKEN = "8852471161:AAEsL0EVtXDSoC5dZqn8jwE4HIZUXgznCeY"
USER_TOKEN = "8881798459:AAGCS7jcbWIsFSBJqYdvZ0cV8fCdIpCULbU"
LOG_TOKEN = "8898459157:AAG4NWos1bUQ0vFl_BM2TKiyM2xaKcjRz9w"

# ===== BOSS =====
BOSS_ID = 8342362734

# ===== ПОСТОЯННЫЕ АДМИНЫ (кроме BOSS) =====
ADMINS = [
    1234567890,  # замени на реальный ID
]

# ===== ИГРОКИ (username: ID) =====
USERS = {
    "blaner": 8850479370,
    "zemix": 1729567467,
}
# ===== БАЗА ДАННЫХ =====
DB_PATH = "database.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    
    # Таблица пользователей
    cur.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER UNIQUE NOT NULL,
            username TEXT,
            is_banned BOOLEAN DEFAULT 0,
            ban_issued_by INTEGER,
            ban_issued_at TEXT
        )
    ''')
    
    # Таблица наказаний
    cur.execute('''
        CREATE TABLE IF NOT EXISTS punishments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            type TEXT NOT NULL,
            duration TEXT,
            issued_by INTEGER NOT NULL,
            issued_at TEXT NOT NULL,
            is_active BOOLEAN DEFAULT 1,
            expires_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users (telegram_id)
        )
    ''')
    
    # Таблица обжалований
    cur.execute('''
        CREATE TABLE IF NOT EXISTS appeals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            punishment_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            text TEXT NOT NULL,
            status TEXT DEFAULT 'pending',
            resolved_by INTEGER,
            resolved_at TEXT,
            resolution_reason TEXT,
            FOREIGN KEY (punishment_id) REFERENCES punishments (id)
        )
    ''')
    
    # Таблица промокодов
    cur.execute('''
        CREATE TABLE IF NOT EXISTS promocodes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT UNIQUE NOT NULL,
            punishment_type TEXT NOT NULL,
            action TEXT NOT NULL,
            action_value INTEGER,
            max_uses INTEGER NOT NULL,
            used_count INTEGER DEFAULT 0,
            created_by INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            is_active BOOLEAN DEFAULT 1
        )
    ''')
    
    # Таблица активаций промокодов
    cur.execute('''
        CREATE TABLE IF NOT EXISTS promo_activations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            promocode_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            activated_at TEXT NOT NULL,
            FOREIGN KEY (promocode_id) REFERENCES promocodes (id)
        )
    ''')
    
    # Таблица временных админов
    cur.execute('''
        CREATE TABLE IF NOT EXISTS temp_admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            issued_by INTEGER NOT NULL,
            issued_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            can_issue BOOLEAN DEFAULT 1,
            can_create_promo BOOLEAN DEFAULT 1,
            can_remove BOOLEAN DEFAULT 0,
            can_handle_appeals BOOLEAN DEFAULT 0,
            can_view_all BOOLEAN DEFAULT 0,
            is_active BOOLEAN DEFAULT 1
        )
    ''')
    
    # Таблица запросов логов
    cur.execute('''
        CREATE TABLE IF NOT EXISTS log_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            log_type TEXT NOT NULL,
            period_days INTEGER NOT NULL,
            status TEXT DEFAULT 'pending',
            requested_at TEXT NOT NULL,
            resolved_by INTEGER,
            resolved_at TEXT,
            file_path TEXT
        )
    ''')
    
    conn.commit()
    
    # Добавляем BOSS в базу
    cur.execute('INSERT OR IGNORE INTO users (telegram_id, username) VALUES (?, ?)', (BOSS_ID, "boss"))
    
    # Добавляем игроков из USERS
    for username, uid in USERS.items():
        cur.execute('INSERT OR IGNORE INTO users (telegram_id, username) VALUES (?, ?)', (uid, username))
    
    conn.commit()
    conn.close()

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn
# ===== УТИЛИТЫ =====
def is_boss(user_id):
    return user_id == BOSS_ID

def is_admin(user_id):
    return user_id in ADMINS

def is_temp_admin(user_id):
    conn = get_db()
    cur = conn.cursor()
    cur.execute('''
        SELECT * FROM temp_admins 
        WHERE user_id = ? AND is_active = 1 AND expires_at > datetime('now')
    ''', (user_id,))
    result = cur.fetchone()
    conn.close()
    return result is not None

def get_temp_admin_permissions(user_id):
    conn = get_db()
    cur = conn.cursor()
    cur.execute('''
        SELECT can_issue, can_create_promo, can_remove, can_handle_appeals, can_view_all
        FROM temp_admins 
        WHERE user_id = ? AND is_active = 1 AND expires_at > datetime('now')
    ''', (user_id,))
    result = cur.fetchone()
    conn.close()
    return dict(result) if result else None

def get_user_by_id(telegram_id):
    conn = get_db()
    cur = conn.cursor()
    cur.execute('SELECT * FROM users WHERE telegram_id = ?', (telegram_id,))
    result = cur.fetchone()
    conn.close()
    return dict(result) if result else None

def get_user_by_username(username):
    conn = get_db()
    cur = conn.cursor()
    cur.execute('SELECT * FROM users WHERE username = ?', (username,))
    result = cur.fetchone()
    conn.close()
    return dict(result) if result else None

def get_active_punishments(user_id):
    conn = get_db()
    cur = conn.cursor()
    cur.execute('''
        SELECT * FROM punishments 
        WHERE user_id = ? AND is_active = 1
        ORDER BY issued_at DESC
    ''', (user_id,))
    results = cur.fetchall()
    conn.close()
    return [dict(r) for r in results]

def get_all_active_punishments():
    conn = get_db()
    cur = conn.cursor()
    cur.execute('''
        SELECT p.*, u.username 
        FROM punishments p
        JOIN users u ON p.user_id = u.telegram_id
        WHERE p.is_active = 1
        ORDER BY p.issued_at DESC
    ''')
    results = cur.fetchall()
    conn.close()
    return [dict(r) for r in results]

def is_user_banned(user_id):
    conn = get_db()
    cur = conn.cursor()
    cur.execute('SELECT is_banned FROM users WHERE telegram_id = ?', (user_id,))
    result = cur.fetchone()
    conn.close()
    return result and result['is_banned'] == 1

def get_user_username(telegram_id):
    conn = get_db()
    cur = conn.cursor()
    cur.execute('SELECT username FROM users WHERE telegram_id = ?', (telegram_id,))
    result = cur.fetchone()
    conn.close()
    return result['username'] if result else str(telegram_id)

def get_username_by_id(telegram_id):
    return get_user_username(telegram_id)

def format_duration(duration_str):
    if duration_str == "∞":
        return "Бессрочно"
    try:
        days = int(duration_str)
        if days == 1:
            return "1 день"
        elif days < 5:
            return f"{days} дня"
        else:
            return f"{days} дней"
    except:
        return duration_str

def parse_duration(text):
    text = text.lower().strip()
    if 'бессрочно' in text or '∞' in text:
        return "∞"
    try:
        if 'день' in text or 'дн' in text:
            num = int(''.join(filter(str.isdigit, text)))
            return str(num)
        elif 'час' in text or 'ч' in text:
            num = int(''.join(filter(str.isdigit, text)))
            return f"{num/24:.2f}".rstrip('0').rstrip('.')
        else:
            return text
    except:
        return text

def get_temp_admins_list():
    conn = get_db()
    cur = conn.cursor()
    cur.execute('''
        SELECT ta.*, u.username 
        FROM temp_admins ta
        JOIN users u ON ta.user_id = u.telegram_id
        WHERE ta.is_active = 1 AND ta.expires_at > datetime('now')
        ORDER BY ta.expires_at ASC
    ''')
    results = cur.fetchall()
    conn.close()
    return [dict(r) for r in results]

def get_all_promocodes():
    conn = get_db()
    cur = conn.cursor()
    cur.execute('''
        SELECT p.*, u.username as created_by_username
        FROM promocodes p
        JOIN users u ON p.created_by = u.telegram_id
        WHERE p.is_active = 1
        ORDER BY p.created_at DESC
    ''')
    results = cur.fetchall()
    conn.close()
    return [dict(r) for r in results]

def get_pending_appeals():
    conn = get_db()
    cur = conn.cursor()
    cur.execute('''
        SELECT a.*, u.username, p.type as punishment_type, p.user_id as punished_user_id
        FROM appeals a
        JOIN punishments p ON a.punishment_id = p.id
        JOIN users u ON a.user_id = u.telegram_id
        WHERE a.status = 'pending'
        ORDER BY a.id ASC
    ''')
    results = cur.fetchall()
    conn.close()
    return [dict(r) for r in results]
# ===== PDF-ГЕНЕРАТОР =====
def generate_pdf_log(user_id=None, period_days=7, log_type="all"):
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4)
    styles = getSampleStyleSheet()
    story = []
    
    # Стили
    title_style = ParagraphStyle('TitleStyle', parent=styles['Heading1'], alignment=TA_CENTER, fontSize=16, spaceAfter=12)
    header_style = ParagraphStyle('HeaderStyle', parent=styles['Heading2'], fontSize=12, spaceAfter=6)
    normal_style = styles['Normal']
    
    # Заголовок
    story.append(Paragraph("APSTBTBOT - ЛОГ-СИСТЕМА", title_style))
    story.append(Paragraph("ОТЧЕТ ПО НАКАЗАНИЯМ", title_style))
    story.append(Spacer(1, 12))
    
    # Информация
    story.append(Paragraph(f"Дата генерации: {datetime.now().strftime('%d.%m.%Y %H:%M')}", normal_style))
    if user_id:
        username = get_user_username(user_id)
        story.append(Paragraph(f"Игрок: @{username} (ID: {user_id})", normal_style))
    story.append(Paragraph(f"Период: {period_days} дней", normal_style))
    story.append(Spacer(1, 12))
    
    # Получаем данные
    conn = get_db()
    cur = conn.cursor()
    
    if user_id:
        # Лог конкретного игрока
        cur.execute('''
            SELECT * FROM punishments 
            WHERE user_id = ? AND issued_at > datetime('now', ?)
            ORDER BY issued_at DESC
        ''', (user_id, f'-{period_days} days'))
        punishments = cur.fetchall()
        
        cur.execute('''
            SELECT * FROM appeals 
            WHERE user_id = ? AND requested_at > datetime('now', ?)
            ORDER BY requested_at DESC
        ''', (user_id, f'-{period_days} days'))
        appeals = cur.fetchall()
        
        cur.execute('''
            SELECT * FROM promo_activations 
            WHERE user_id = ? AND activated_at > datetime('now', ?)
            ORDER BY activated_at DESC
        ''', (user_id, f'-{period_days} days'))
        promos = cur.fetchall()
    else:
        # Общий лог
        cur.execute('''
            SELECT p.*, u.username 
            FROM punishments p
            JOIN users u ON p.user_id = u.telegram_id
            WHERE p.issued_at > datetime('now', ?)
            ORDER BY p.issued_at DESC
        ''', (f'-{period_days} days',))
        punishments = cur.fetchall()
        
        cur.execute('''
            SELECT a.*, u.username 
            FROM appeals a
            JOIN users u ON a.user_id = u.telegram_id
            WHERE a.requested_at > datetime('now', ?)
            ORDER BY a.requested_at DESC
        ''', (f'-{period_days} days',))
        appeals = cur.fetchall()
        
        cur.execute('''
            SELECT pa.*, u.username, p.code 
            FROM promo_activations pa
            JOIN users u ON pa.user_id = u.telegram_id
            JOIN promocodes p ON pa.promocode_id = p.id
            WHERE pa.activated_at > datetime('now', ?)
            ORDER BY pa.activated_at DESC
        ''', (f'-{period_days} days',))
        promos = cur.fetchall()
    
    conn.close()
    
    # Статистика
    story.append(Paragraph("ОБЩАЯ СТАТИСТИКА", header_style))
    total = len(punishments)
    active = sum(1 for p in punishments if p['is_active'])
    story.append(Paragraph(f"Всего наказаний: {total}", normal_style))
    story.append(Paragraph(f"Активных: {active}", normal_style))
    story.append(Paragraph(f"Снятых: {total - active}", normal_style))
    story.append(Spacer(1, 12))
    
    # Таблица наказаний
    if punishments:
        story.append(Paragraph("СПИСОК НАКАЗАНИЙ", header_style))
        data = [["№", "Игрок", "Тип", "Срок", "Выдал", "Дата", "Статус"]]
        for i, p in enumerate(punishments, 1):
            username = p.get('username', get_user_username(p['user_id']))
            duration = format_duration(p['duration'])
            issued_by = get_user_username(p['issued_by'])
            status = "АКТИВНО" if p['is_active'] else "СНЯТО"
            data.append([
                str(i), 
                f"@{username}", 
                p['type'], 
                duration, 
                f"@{issued_by}", 
                p['issued_at'][:16], 
                status
            ])
        table = Table(data, colWidths=[30, 80, 80, 60, 80, 100, 70])
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 10),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 8),
            ('BACKGROUND', (0, 1), (-1, -1), colors.beige),
            ('GRID', (0, 0), (-1, -1), 1, colors.black)
        ]))
        story.append(table)
        story.append(Spacer(1, 12))
    
    # Обжалования
    if appeals:
        story.append(Paragraph("ОБЖАЛОВАНИЯ", header_style))
        data = [["№", "Игрок", "Наказание", "Статус", "Решил", "Дата"]]
        for i, a in enumerate(appeals, 1):
            username = a.get('username', get_user_username(a['user_id']))
            status = a['status'].upper()
            resolved_by = get_user_username(a['resolved_by']) if a['resolved_by'] else "-"
            data.append([
                str(i),
                f"@{username}",
                a.get('punishment_type', '-'),
                status,
                f"@{resolved_by}",
                a['requested_at'][:16]
            ])
        table = Table(data, colWidths=[30, 80, 80, 70, 80, 100])
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 10),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 8),
            ('BACKGROUND', (0, 1), (-1, -1), colors.beige),
            ('GRID', (0, 0), (-1, -1), 1, colors.black)
        ]))
        story.append(table)
        story.append(Spacer(1, 12))
    
    # Промокоды
    if promos:
        story.append(Paragraph("АКТИВАЦИИ ПРОМОКОДОВ", header_style))
        data = [["№", "Игрок", "Код", "Дата"]]
        for i, pr in enumerate(promos, 1):
            username = pr.get('username', get_user_username(pr['user_id']))
            code = pr.get('code', '-')
            data.append([
                str(i),
                f"@{username}",
                code,
                pr['activated_at'][:16]
            ])
        table = Table(data, colWidths=[30, 80, 80, 100])
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 10),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 8),
            ('BACKGROUND', (0, 1), (-1, -1), colors.beige),
            ('GRID', (0, 0), (-1, -1), 1, colors.black)
        ]))
        story.append(table)
    
    doc.build(story)
    buffer.seek(0)
    return buffer
# ===== ПОЛЬЗОВАТЕЛЬСКИЙ БОТ =====
user_app = None

async def user_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if is_user_banned(user_id):
        await update.message.reply_text(
            "🚫 ВАС ИСКЛЮЧИЛИ ИЗ КОМПАНИИ\n\n"
            "Причина: Бан\n"
            "Доступно только обжалование."
        )
        return
    
    kb = [
        [InlineKeyboardButton("📋 Мои наказания", callback_data="user_my_punishments")],
        [InlineKeyboardButton("📝 Обжаловать наказание", callback_data="user_appeal")],
    ]
    
    if is_temp_admin(user_id):
        kb.append([InlineKeyboardButton("🔑 Админ-панель", callback_data="user_admin_panel")])
    
    if not is_user_banned(user_id):
        kb.append([InlineKeyboardButton("🎟 Активировать промокод", callback_data="user_promo")])
        kb.append([InlineKeyboardButton("📄 Запросить мой лог", callback_data="user_request_log")])
    
    await update.message.reply_text(
        f"👋 Привет, {update.effective_user.first_name}!\n\n"
        "Это бот для управления наказаниями.",
        reply_markup=InlineKeyboardMarkup(kb)
    )

async def user_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = update.effective_user.id
    data = query.data
    
    if is_user_banned(user_id) and data not in ["user_appeal", "user_start"]:
        await query.edit_message_text("🚫 Вы забанены. Доступно только обжалование.")
        return
    
    if data == "user_my_punishments":
        punishments = get_active_punishments(user_id)
        if not punishments:
            await query.edit_message_text("📋 У вас нет активных наказаний.")
            return
        text = "📋 ВАШИ НАКАЗАНИЯ:\n\n"
        for i, p in enumerate(punishments, 1):
            duration = format_duration(p['duration'])
            issued_by = get_user_username(p['issued_by'])
            text += f"{i}. {p['type']} | Срок: {duration} | Выдал: @{issued_by}\n"
        await query.edit_message_text(text)
    
    elif data == "user_appeal":
        punishments = get_active_punishments(user_id)
        if not punishments:
            await query.edit_message_text("📝 У вас нет активных наказаний для обжалования.")
            return
        context.user_data['appeal_step'] = 'select'
        kb = []
        for i, p in enumerate(punishments, 1):
            kb.append([InlineKeyboardButton(
                f"{i}. {p['type']} (выдал: @{get_user_username(p['issued_by'])})",
                callback_data=f"appeal_{p['id']}"
            )])
        kb.append([InlineKeyboardButton("◀️ Назад", callback_data="user_start")])
        await query.edit_message_text(
            "📝 Выберите наказание для обжалования:",
            reply_markup=InlineKeyboardMarkup(kb)
        )
    
    elif data.startswith("appeal_"):
        pun_id = int(data.split('_')[1])
        context.user_data['appeal_punishment_id'] = pun_id
        context.user_data['appeal_step'] = 'text'
        await query.edit_message_text(
            "📝 Напишите причину обжалования:\n\n"
            "Отправьте текстовое сообщение."
        )
    
    elif data == "user_promo":
        await query.edit_message_text(
            "🎟 ВВЕДИТЕ ПРОМОКОД:\n\n"
            "Отправьте код текстовым сообщением."
        )
        context.user_data['promo_step'] = 'waiting'
    
    elif data == "user_request_log":
        kb = [
            [InlineKeyboardButton("📆 За сегодня", callback_data="log_req_1")],
            [InlineKeyboardButton("📆 За неделю", callback_data="log_req_7")],
            [InlineKeyboardButton("📆 За месяц", callback_data="log_req_30")],
            [InlineKeyboardButton("📆 Всё время", callback_data="log_req_0")],
            [InlineKeyboardButton("◀️ Назад", callback_data="user_start")],
        ]
        await query.edit_message_text(
            "📄 ВЫБЕРИТЕ ПЕРИОД ДЛЯ ЛОГА:",
            reply_markup=InlineKeyboardMarkup(kb)
        )
    
    elif data.startswith("log_req_"):
        days = int(data.split('_')[2])
        conn = get_db()
        cur = conn.cursor()
        cur.execute('''
            INSERT INTO log_requests (user_id, log_type, period_days, requested_at, status)
            VALUES (?, ?, ?, ?, 'pending')
        ''', (user_id, 'my_logs', days, datetime.now().isoformat()))
        conn.commit()
        conn.close()
        await query.edit_message_text(
            f"✅ ЗАПРОС ОТПРАВЛЕН!\n\n"
            f"Тип: Мои наказания\n"
            f"Период: {days if days > 0 else 'всё время'} дней\n\n"
            "Ожидайте одобрения BOSS."
        )
    
    elif data == "user_admin_panel":
        if not is_temp_admin(user_id):
            await query.edit_message_text("⛔ У вас нет прав администратора.")
            return
        perms = get_temp_admin_permissions(user_id)
        if not perms:
            await query.edit_message_text("⛔ Ваши права истекли.")
            return
        kb = []
        if perms['can_issue']:
            kb.append([InlineKeyboardButton("➕ Выдать наказание", callback_data="temp_issue")])
        if perms['can_create_promo']:
            kb.append([InlineKeyboardButton("🎫 Создать промокод", callback_data="temp_create_promo")])
        kb.append([InlineKeyboardButton("◀️ Назад", callback_data="user_start")])
        await query.edit_message_text(
            f"🔑 ВРЕМЕННАЯ АДМИН-ПАНЕЛЬ\n\n"
            f"До окончания прав: проверьте статус\n",
            reply_markup=InlineKeyboardMarkup(kb)
        )

async def user_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text
    
    if is_user_banned(user_id):
        await update.message.reply_text("🚫 Вы забанены. Доступно только обжалование.")
        return
    
    # Обработка текста обжалования
    if context.user_data.get('appeal_step') == 'text':
        pun_id = context.user_data.get('appeal_punishment_id')
        conn = get_db()
        cur = conn.cursor()
        cur.execute('''
            INSERT INTO appeals (punishment_id, user_id, text, status, requested_at)
            VALUES (?, ?, ?, 'pending', ?)
        ''', (pun_id, user_id, text, datetime.now().isoformat()))
        conn.commit()
        conn.close()
        context.user_data['appeal_step'] = None
        await update.message.reply_text(
            "✅ ВАША ЖАЛОБА ОТПРАВЛЕНА!\n\n"
            "Ожидайте решения администратора."
        )
        return
    
    # Обработка промокода
    if context.user_data.get('promo_step') == 'waiting':
        code = text.strip()
        conn = get_db()
        cur = conn.cursor()
        cur.execute('SELECT * FROM promocodes WHERE code = ? AND is_active = 1', (code,))
        promo = cur.fetchone()
        if not promo:
            await update.message.reply_text("❌ Промокод не найден или неактивен.")
            context.user_data['promo_step'] = None
            return
        if promo['used_count'] >= promo['max_uses']:
            await update.message.reply_text("❌ Промокод уже использован максимальное число раз.")
            context.user_data['promo_step'] = None
            return
        # Проверяем есть ли у пользователя такое наказание
        cur.execute('''
            SELECT * FROM punishments 
            WHERE user_id = ? AND type = ? AND is_active = 1
        ''', (user_id, promo['punishment_type']))
        pun = cur.fetchone()
        if not pun:
            await update.message.reply_text(f"❌ У вас нет активного наказания типа '{promo['punishment_type']}'.")
            context.user_data['promo_step'] = None
            return
        # Применяем промокод
        if promo['action'] == 'remove':
            cur.execute('UPDATE punishments SET is_active = 0 WHERE id = ?', (pun['id'],))
            await update.message.reply_text(f"✅ Наказание '{promo['punishment_type']}' снято!")
        elif promo['action'] == 'reduce':
            cur.execute('''
                UPDATE punishments 
                SET duration = CAST(duration AS INTEGER) - ? 
                WHERE id = ? AND CAST(duration AS INTEGER) > ?
            ''', (promo['action_value'], pun['id'], promo['action_value']))
            await update.message.reply_text(f"✅ Срок наказания уменьшен на {promo['action_value']} минут!")
        cur.execute('''
            UPDATE promocodes SET used_count = used_count + 1 WHERE id = ?
        ''', (promo['id'],))
        cur.execute('''
            INSERT INTO promo_activations (promocode_id, user_id, activated_at)
            VALUES (?, ?, ?)
        ''', (promo['id'], user_id, datetime.now().isoformat()))
        conn.commit()
        conn.close()
        context.user_data['promo_step'] = None
        return
    
    await update.message.reply_text("Используйте кнопки меню.")

def setup_user_bot():
    global user_app
    user_app = Application.builder().token(USER_TOKEN).build()
    user_app.add_handler(CommandHandler("start", user_start))
    user_app.add_handler(CallbackQueryHandler(user_callback))
    user_app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, user_message))
    return user_app
# ===== АДМИН-БОТ =====
admin_app = None

async def admin_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not is_boss(user_id):
        await update.message.reply_text("⛔ ДОСТУП ЗАПРЕЩЕН\n\nАдмин-бот доступен только BOSS.")
        return
    kb = [
        [InlineKeyboardButton("➕ Выдать наказание", callback_data="admin_issue")],
        [InlineKeyboardButton("📋 Все наказания", callback_data="admin_all_punishments")],
        [InlineKeyboardButton("⏳ Обжалования", callback_data="admin_appeals")],
        [InlineKeyboardButton("👥 Управление админами", callback_data="admin_manage_admins")],
        [InlineKeyboardButton("🎫 Создать промокод", callback_data="admin_create_promo")],
        [InlineKeyboardButton("👑 Панель Босса", callback_data="admin_boss_panel")],
        [InlineKeyboardButton("📄 Запросы логов", callback_data="admin_log_requests")],
    ]
    await update.message.reply_text(
        "👑 АДМИН-ПАНЕЛЬ BOSS\n\nВыберите действие:",
        reply_markup=InlineKeyboardMarkup(kb)
    )

async def admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = update.effective_user.id
    if not is_boss(user_id):
        await query.edit_message_text("⛔ Доступ запрещен.")
        return
    data = query.data

    if data == "admin_issue":
        kb = []
        for username, uid in USERS.items():
            if uid != BOSS_ID:
                kb.append([InlineKeyboardButton(f"@{username}", callback_data=f"issue_user_{uid}")])
        kb.append([InlineKeyboardButton("◀️ Назад", callback_data="admin_start")])
        await query.edit_message_text(
            "➕ ВЫДАТЬ НАКАЗАНИЕ\n\nВыберите игрока:",
            reply_markup=InlineKeyboardMarkup(kb)
        )

    elif data.startswith("issue_user_"):
        target_id = int(data.split('_')[2])
        if target_id == BOSS_ID:
            await query.edit_message_text("⛔ Невозможно выдать наказание на BOSS.")
            return
        context.user_data['issue_target'] = target_id
        kb = [
            [InlineKeyboardButton("🚬 Не курить", callback_data="issue_type_not_smoke")],
            [InlineKeyboardButton("🚶 Не идти до Влада", callback_data="issue_type_not_vlad")],
            [InlineKeyboardButton("🔨 Бан", callback_data="issue_type_ban")],
            [InlineKeyboardButton("◀️ Назад", callback_data="admin_issue")],
        ]
        await query.edit_message_text(
            f"Выберите тип наказания для @{get_user_username(target_id)}:",
            reply_markup=InlineKeyboardMarkup(kb)
        )

    elif data.startswith("issue_type_"):
        ptype = data.split('_')[2]
        if ptype == "ban":
            conn = get_db()
            cur = conn.cursor()
            cur.execute('UPDATE users SET is_banned = 1, ban_issued_by = ?, ban_issued_at = ? WHERE telegram_id = ?',
                        (user_id, datetime.now().isoformat(), context.user_data['issue_target']))
            cur.execute('''
                INSERT INTO punishments (user_id, type, duration, issued_by, issued_at, is_active)
                VALUES (?, ?, ?, ?, ?, 1)
            ''', (context.user_data['issue_target'], 'Бан', '∞', user_id, datetime.now().isoformat()))
            conn.commit()
            conn.close()
            await query.edit_message_text(f"✅ БАН выдан игроку @{get_user_username(context.user_data['issue_target'])}")
            context.user_data['issue_target'] = None
            return
        context.user_data['issue_type'] = ptype
        await query.edit_message_text(
            f"Введите срок наказания:\n\n"
            "Примеры: 3 дня, 1 день, 5 дней\n"
            "Или напишите 'бессрочно'"
        )
        context.user_data['issue_step'] = 'waiting_duration'

    elif data == "admin_all_punishments":
        punishments = get_all_active_punishments()
        if not punishments:
            await query.edit_message_text("📋 Нет активных наказаний.")
            return
        text = "📋 ВСЕ НАКАЗАНИЯ:\n\n"
        for i, p in enumerate(punishments[:20], 1):
            duration = format_duration(p['duration'])
            issued_by = get_user_username(p['issued_by'])
            text += f"{i}. @{p['username']} | {p['type']} | {duration} | выдал: @{issued_by}\n"
        if len(punishments) > 20:
            text += f"\n... и еще {len(punishments) - 20} наказаний"
        await query.edit_message_text(text)

    elif data == "admin_appeals":
        appeals = get_pending_appeals()
        if not appeals:
            await query.edit_message_text("⏳ Нет ожидающих обжалований.")
            return
        kb = []
        for a in appeals:
            username = get_user_username(a['user_id'])
            kb.append([InlineKeyboardButton(
                f"@{username} - {a['punishment_type']}",
                callback_data=f"appeal_review_{a['id']}"
            )])
        kb.append([InlineKeyboardButton("◀️ Назад", callback_data="admin_start")])
        await query.edit_message_text(
            f"⏳ ОБЖАЛОВАНИЯ ({len(appeals)}):\n\nВыберите:",
            reply_markup=InlineKeyboardMarkup(kb)
        )

    elif data.startswith("appeal_review_"):
        appeal_id = int(data.split('_')[2])
        context.user_data['appeal_id'] = appeal_id
        conn = get_db()
        cur = conn.cursor()
        cur.execute('''
            SELECT a.*, u.username, p.type as punishment_type, p.user_id as punished_user_id
            FROM appeals a
            JOIN users u ON a.user_id = u.telegram_id
            JOIN punishments p ON a.punishment_id = p.id
            WHERE a.id = ?
        ''', (appeal_id,))
        appeal = cur.fetchone()
        conn.close()
        kb = [
            [InlineKeyboardButton("✅ Одобрить", callback_data="appeal_approve")],
            [InlineKeyboardButton("❌ Отклонить", callback_data="appeal_reject")],
            [InlineKeyboardButton("◀️ Назад", callback_data="admin_appeals")],
        ]
        await query.edit_message_text(
            f"📋 ОБЖАЛОВАНИЕ #{appeal_id}\n\n"
            f"Игрок: @{appeal['username']}\n"
            f"Наказание: {appeal['punishment_type']}\n"
            f"Текст: {appeal['text']}\n"
            f"Дата: {appeal['requested_at'][:16]}",
            reply_markup=InlineKeyboardMarkup(kb)
        )

    elif data == "appeal_approve":
        appeal_id = context.user_data.get('appeal_id')
        if not appeal_id:
            return
        conn = get_db()
        cur = conn.cursor()
        cur.execute('SELECT punishment_id, user_id FROM appeals WHERE id = ?', (appeal_id,))
        appeal = cur.fetchone()
        if appeal:
            cur.execute('UPDATE punishments SET is_active = 0 WHERE id = ?', (appeal['punishment_id'],))
            cur.execute('UPDATE users SET is_banned = 0 WHERE telegram_id = ?', (appeal['user_id'],))
            cur.execute('''
                UPDATE appeals SET status = 'approved', resolved_by = ?, resolved_at = ?
                WHERE id = ?
            ''', (user_id, datetime.now().isoformat(), appeal_id))
            conn.commit()
        conn.close()
        await query.edit_message_text(f"✅ Обжалование #{appeal_id} одобрено! Наказание снято.")

    elif data == "appeal_reject":
        await query.edit_message_text(
            "❌ Введите причину отклонения обжалования:\n\n"
            "Отправьте текстовое сообщение."
        )
        context.user_data['appeal_reject_step'] = True

    elif data == "admin_create_promo":
        context.user_data['promo_step'] = 'type'
        kb = [
            [InlineKeyboardButton("🚬 Не курить", callback_data="promo_type_not_smoke")],
            [InlineKeyboardButton("🚶 Не идти до Влада", callback_data="promo_type_not_vlad")],
            [InlineKeyboardButton("🔨 Бан", callback_data="promo_type_ban")],
            [InlineKeyboardButton("◀️ Назад", callback_data="admin_start")],
        ]
        await query.edit_message_text(
            "🎫 СОЗДАНИЕ ПРОМОКОДА\n\n"
            "Выберите тип наказания:",
            reply_markup=InlineKeyboardMarkup(kb)
        )

    elif data.startswith("promo_type_"):
        ptype = data.split('_')[2]
        context.user_data['promo_punishment_type'] = ptype
        context.user_data['promo_step'] = 'action'
        kb = [
            [InlineKeyboardButton("✅ Снять полностью", callback_data="promo_action_remove")],
            [InlineKeyboardButton("➖ -10 минут", callback_data="promo_action_reduce_10")],
            [InlineKeyboardButton("➖ -30 минут", callback_data="promo_action_reduce_30")],
            [InlineKeyboardButton("➖ -1 час", callback_data="promo_action_reduce_60")],
            [InlineKeyboardButton("◀️ Назад", callback_data="admin_create_promo")],
        ]
        await query.edit_message_text(
            "Выберите действие промокода:",
            reply_markup=InlineKeyboardMarkup(kb)
        )

    elif data.startswith("promo_action_"):
        action = data.split('_')[2]
        if action == "remove":
            context.user_data['promo_action'] = 'remove'
            context.user_data['promo_action_value'] = 0
        else:
            context.user_data['promo_action'] = 'reduce'
            context.user_data['promo_action_value'] = int(action)
        context.user_data['promo_step'] = 'max_uses'
        await query.edit_message_text(
            "Введите максимальное количество использований промокода:\n\n"
            "Введите число (например, 5)"
        )

    elif data == "admin_boss_panel":
        kb = [
            [InlineKeyboardButton("👥 Временные админы", callback_data="boss_temp_admins")],
            [InlineKeyboardButton("🎫 Управление промокодами", callback_data="boss_manage_promos")],
            [InlineKeyboardButton("📊 Все админы", callback_data="boss_all_admins")],
            [InlineKeyboardButton("◀️ Назад", callback_data="admin_start")],
        ]
        await query.edit_message_text(
            "👑 ПАНЕЛЬ БОССА\n\nВыберите действие:",
            reply_markup=InlineKeyboardMarkup(kb)
        )

    elif data == "boss_temp_admins":
        temp_admins = get_temp_admins_list()
        text = "👥 ВРЕМЕННЫЕ АДМИНЫ:\n\n"
        if not temp_admins:
            text += "Нет временных админов."
        for ta in temp_admins:
            expires = ta['expires_at'][:16]
            text += f"@{ta['username']} | до {expires}\n"
            text += f"  Выдача: {'✅' if ta['can_issue'] else '❌'}\n"
            text += f"  Промокоды: {'✅' if ta['can_create_promo'] else '❌'}\n\n"
        kb = [
            [InlineKeyboardButton("➕ Выдать права", callback_data="boss_give_temp")],
            [InlineKeyboardButton("✖️ Забрать права", callback_data="boss_remove_temp")],
            [InlineKeyboardButton("◀️ Назад", callback_data="admin_boss_panel")],
        ]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb))

    elif data == "boss_give_temp":
        kb = []
        for username, uid in USERS.items():
            if uid != BOSS_ID:
                kb.append([InlineKeyboardButton(f"@{username}", callback_data=f"give_temp_{uid}")])
        kb.append([InlineKeyboardButton("◀️ Назад", callback_data="boss_temp_admins")])
        await query.edit_message_text(
            "➕ ВЫДАТЬ ВРЕМЕННЫЕ ПРАВА\n\n"
            "Выберите игрока:",
            reply_markup=InlineKeyboardMarkup(kb)
        )

    elif data.startswith("give_temp_"):
        target_id = int(data.split('_')[2])
        context.user_data['temp_target'] = target_id
        kb = [
            [InlineKeyboardButton("1 час", callback_data="temp_time_1")],
            [InlineKeyboardButton("3 часа", callback_data="temp_time_3")],
            [InlineKeyboardButton("6 часов", callback_data="temp_time_6")],
            [InlineKeyboardButton("12 часов", callback_data="temp_time_12")],
            [InlineKeyboardButton("1 день", callback_data="temp_time_24")],
            [InlineKeyboardButton("◀️ Назад", callback_data="boss_give_temp")],
        ]
        await query.edit_message_text(
            f"Выберите срок для @{get_user_username(target_id)}:",
            reply_markup=InlineKeyboardMarkup(kb)
        )

    elif data.startswith("temp_time_"):
        hours = int(data.split('_')[2])
        target_id = context.user_data['temp_target']
        expires = datetime.now() + timedelta(hours=hours)
        conn = get_db()
        cur = conn.cursor()
        cur.execute('''
            INSERT INTO temp_admins (user_id, issued_by, issued_at, expires_at, can_issue, can_create_promo)
            VALUES (?, ?, ?, ?, 1, 1)
        ''', (target_id, user_id, datetime.now().isoformat(), expires.isoformat()))
        conn.commit()
        conn.close()
        await query.edit_message_text(
            f"✅ @{get_user_username(target_id)} назначен временным админом на {hours} часов!"
        )

    elif data == "boss_remove_temp":
        temp_admins = get_temp_admins_list()
        if not temp_admins:
            await query.edit_message_text("Нет временных админов.")
            return
        kb = []
        for ta in temp_admins:
            kb.append([InlineKeyboardButton(f"@{ta['username']}", callback_data=f"remove_temp_{ta['id']}")])
        kb.append([InlineKeyboardButton("◀️ Назад", callback_data="boss_temp_admins")])
        await query.edit_message_text(
            "✖️ ЗАБРАТЬ ПРАВА\n\n"
            "Выберите временного админа:",
            reply_markup=InlineKeyboardMarkup(kb)
        )

    elif data.startswith("remove_temp_"):
        temp_id = int(data.split('_')[2])
        conn = get_db()
        cur = conn.cursor()
        cur.execute('UPDATE temp_admins SET is_active = 0 WHERE id = ?', (temp_id,))
        conn.commit()
        conn.close()
        await query.edit_message_text(f"✅ Права отозваны!")

    elif data == "boss_manage_promos":
        promos = get_all_promocodes()
        text = "🎫 ВСЕ ПРОМОКОДЫ:\n\n"
        if not promos:
            text += "Нет активных промокодов."
        for p in promos:
            text += f"📌 {p['code']}\n"
            text += f"  Наказание: {p['punishment_type']}\n"
            text += f"  Осталось: {p['used_count']}/{p['max_uses']}\n"
            text += f"  Создал: @{p['created_by_username']}\n\n"
        kb = [
            [InlineKeyboardButton("🗑 Удалить", callback_data="boss_delete_promo")],
            [InlineKeyboardButton("◀️ Назад", callback_data="admin_boss_panel")],
        ]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb))

    elif data == "boss_delete_promo":
        promos = get_all_promocodes()
        if not promos:
            await query.edit_message_text("Нет активных промокодов.")
            return
        kb = []
        for p in promos:
            kb.append([InlineKeyboardButton(p['code'], callback_data=f"delete_promo_{p['id']}")])
        kb.append([InlineKeyboardButton("◀️ Назад", callback_data="boss_manage_promos")])
        await query.edit_message_text(
            "🗑 ВЫБЕРИТЕ ПРОМОКОД ДЛЯ УДАЛЕНИЯ:",
            reply_markup=InlineKeyboardMarkup(kb)
        )

    elif data.startswith("delete_promo_"):
        promo_id = int(data.split('_')[2])
        conn = get_db()
        cur = conn.cursor()
        cur.execute('UPDATE promocodes SET is_active = 0 WHERE id = ?', (promo_id,))
        conn.commit()
        conn.close()
        await query.edit_message_text("✅ Промокод удален!")

    elif data == "boss_all_admins":
        temp_admins = get_temp_admins_list()
        text = "📊 ВСЕ АДМИНЫ:\n\n"
        text += "Постоянные:\n"
        text += f"  @boss (BOSS) — полный доступ\n"
        for admin_id in ADMINS:
            text += f"  @{get_user_username(admin_id)} — постоянный\n"
        text += "\nВременные:\n"
        if not temp_admins:
            text += "  Нет временных админов"
        for ta in temp_admins:
            expires = ta['expires_at'][:16]
            text += f"  @{ta['username']} | до {expires}\n"
        await query.edit_message_text(text)

    elif data == "admin_log_requests":
        conn = get_db()
        cur = conn.cursor()
        cur.execute('''
            SELECT lr.*, u.username 
            FROM log_requests lr
            JOIN users u ON lr.user_id = u.telegram_id
            WHERE lr.status = 'pending'
            ORDER BY lr.requested_at ASC
        ''')
        requests = cur.fetchall()
        conn.close()
        if not requests:
            await query.edit_message_text("📄 Нет ожидающих запросов логов.")
            return
        kb = []
        for r in requests:
            kb.append([InlineKeyboardButton(
                f"@{r['username']} - {r['period_days']} дней",
                callback_data=f"log_req_approve_{r['id']}"
            )])
        kb.append([InlineKeyboardButton("◀️ Назад", callback_data="admin_start")])
        await query.edit_message_text(
            f"📄 ЗАПРОСЫ ЛОГОВ ({len(requests)}):\n\n"
            "Выберите для одобрения:",
            reply_markup=InlineKeyboardMarkup(kb)
        )

    elif data.startswith("log_req_approve_"):
        req_id = int(data.split('_')[3])
        conn = get_db()
        cur = conn.cursor()
        cur.execute('SELECT user_id, period_days FROM log_requests WHERE id = ?', (req_id,))
        req = cur.fetchone()
        if req:
            pdf = generate_pdf_log(req['user_id'], req['period_days'], 'my_logs')
            cur.execute('''
                UPDATE log_requests SET status = 'approved', resolved_by = ?, resolved_at = ?
                WHERE id = ?
            ''', (user_id, datetime.now().isoformat(), req_id))
            conn.commit()
            # Отправляем PDF пользователю
            await context.bot.send_document(
                chat_id=req['user_id'],
                document=pdf,
                filename=f"log_{get_user_username(req['user_id'])}_{datetime.now().strftime('%Y%m%d')}.pdf",
                caption="✅ Ваш запрос лога одобрен!"
            )
            await query.edit_message_text(f"✅ Лог отправлен пользователю!")
        conn.close()

    elif data == "admin_start":
        await admin_start(update, context)

async def admin_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not is_boss(user_id):
        return
    text = update.message.text

    if context.user_data.get('issue_step') == 'waiting_duration':
        duration = parse_duration(text)
        target_id = context.user_data.get('issue_target')
        ptype = context.user_data.get('issue_type')
        if not target_id or not ptype:
            return
        conn = get_db()
        cur = conn.cursor()
        cur.execute('''
            INSERT INTO punishments (user_id, type, duration, issued_by, issued_at, is_active)
            VALUES (?, ?, ?, ?, ?, 1)
        ''', (target_id, ptype, duration, user_id, datetime.now().isoformat()))
        conn.commit()
        conn.close()
        context.user_data['issue_step'] = None
        await update.message.reply_text(
            f"✅ Наказание '{ptype}' выдано @{get_user_username(target_id)} на срок {duration}!"
        )

    elif context.user_data.get('promo_step') == 'max_uses':
        try:
            max_uses = int(text)
            if max_uses < 1:
                raise ValueError
            code = f"{context.user_data['promo_punishment_type'][:4]}{datetime.now().strftime('%H%M')}"
            conn = get_db()
            cur = conn.cursor()
            cur.execute('''
                INSERT INTO promocodes (code, punishment_type, action, action_value, max_uses, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (
                code,
                context.user_data['promo_punishment_type'],
                context.user_data['promo_action'],
                context.user_data['promo_action_value'],
                max_uses,
                user_id,
                datetime.now().isoformat()
            ))
            conn.commit()
            conn.close()
            context.user_data['promo_step'] = None
            await update.message.reply_text(
                f"✅ Промокод создан!\n\n"
                f"Код: {code}\n"
                f"Тип: {context.user_data['promo_punishment_type']}\n"
                f"Использований: {max_uses}"
            )
        except ValueError:
            await update.message.reply_text("❌ Введите число больше 0.")

    elif context.user_data.get('appeal_reject_step'):
        appeal_id = context.user_data.get('appeal_id')
        if not appeal_id:
            return
        conn = get_db()
        cur = conn.cursor()
        cur.execute('''
            UPDATE appeals SET status = 'rejected', resolved_by = ?, resolved_at = ?, resolution_reason = ?
            WHERE id = ?
        ''', (user_id, datetime.now().isoformat(), text, appeal_id))
        conn.commit()
        conn.close()
        context.user_data['appeal_reject_step'] = None
        await update.message.reply_text(f"❌ Обжалование #{appeal_id} отклонено.")

def setup_admin_bot():
    global admin_app
    admin_app = Application.builder().token(ADMIN_TOKEN).build()
    admin_app.add_handler(CommandHandler("start", admin_start))
    admin_app.add_handler(CallbackQueryHandler(admin_callback))
    admin_app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, admin_message))
    return admin_app
# ===== ЛОГ-БОТ =====
log_app = None

async def log_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not is_boss(user_id):
        await update.message.reply_text("⛔ ДОСТУП ЗАПРЕЩЕН\n\nЛог-бот доступен только BOSS.")
        return
    kb = [
        [InlineKeyboardButton("📋 Все наказания", callback_data="log_all")],
        [InlineKeyboardButton("👤 Лог игрока", callback_data="log_user")],
        [InlineKeyboardButton("👑 Временные админы", callback_data="log_temp_admins")],
        [InlineKeyboardButton("🎫 Промокоды", callback_data="log_promos")],
        [InlineKeyboardButton("⚖️ Обжалования", callback_data="log_appeals")],
        [InlineKeyboardButton("📊 Полный отчет", callback_data="log_full")],
    ]
    await update.message.reply_text(
        "📄 ЛОГ-БОТ\n\nВыберите тип лога:",
        reply_markup=InlineKeyboardMarkup(kb)
    )

async def log_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = update.effective_user.id
    if not is_boss(user_id):
        await query.edit_message_text("⛔ Доступ запрещен.")
        return
    data = query.data

    if data == "log_all":
        context.user_data['log_type'] = 'all'
        await show_period_selection(query, "Все наказания")
    
    elif data == "log_user":
        kb = []
        for username, uid in USERS.items():
            kb.append([InlineKeyboardButton(f"@{username}", callback_data=f"log_user_{uid}")])
        kb.append([InlineKeyboardButton("◀️ Назад", callback_data="log_start")])
        await query.edit_message_text(
            "👤 ВЫБЕРИТЕ ИГРОКА:",
            reply_markup=InlineKeyboardMarkup(kb)
        )
    
    elif data.startswith("log_user_"):
        target_id = int(data.split('_')[2])
        context.user_data['log_target'] = target_id
        context.user_data['log_type'] = 'user'
        await show_period_selection(query, f"Лог @{get_user_username(target_id)}")
    
    elif data == "log_temp_admins":
        context.user_data['log_type'] = 'temp_admins'
        await show_period_selection(query, "Временные админы")
    
    elif data == "log_promos":
        context.user_data['log_type'] = 'promos'
        await show_period_selection(query, "Промокоды")
    
    elif data == "log_appeals":
        context.user_data['log_type'] = 'appeals'
        await show_period_selection(query, "Обжалования")
    
    elif data == "log_full":
        context.user_data['log_type'] = 'full'
        await show_period_selection(query, "Полный отчет")
    
    elif data.startswith("log_period_"):
        days = int(data.split('_')[2])
        log_type = context.user_data.get('log_type', 'all')
        target = context.user_data.get('log_target')
        
        await query.edit_message_text("⏳ Генерация PDF...")
        
        if log_type == 'user' and target:
            pdf = generate_pdf_log(target, days, 'user')
            filename = f"log_{get_user_username(target)}_{datetime.now().strftime('%Y%m%d')}.pdf"
            caption = f"📄 Лог игрока @{get_user_username(target)} за {days if days > 0 else 'все'} дней"
        else:
            pdf = generate_pdf_log(None, days, log_type)
            filename = f"log_{log_type}_{datetime.now().strftime('%Y%m%d')}.pdf"
            caption = f"📄 Отчет '{log_type}' за {days if days > 0 else 'все'} дней"
        
        await query.message.reply_document(
            document=pdf,
            filename=filename,
            caption=caption
        )
        await query.message.delete()

async def show_period_selection(query, title):
    kb = [
        [InlineKeyboardButton("📆 За сегодня", callback_data="log_period_1")],
        [InlineKeyboardButton("📆 За неделю", callback_data="log_period_7")],
        [InlineKeyboardButton("📆 За месяц", callback_data="log_period_30")],
        [InlineKeyboardButton("📆 Всё время", callback_data="log_period_0")],
        [InlineKeyboardButton("◀️ Назад", callback_data="log_start")],
    ]
    await query.edit_message_text(
        f"📄 {title}\n\nВыберите период:",
        reply_markup=InlineKeyboardMarkup(kb)
    )

async def log_start_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await log_start(update, context)

def setup_log_bot():
    global log_app
    log_app = Application.builder().token(LOG_TOKEN).build()
    log_app.add_handler(CommandHandler("start", log_start))
    log_app.add_handler(CallbackQueryHandler(log_callback))
    log_app.add_handler(CallbackQueryHandler(log_start_callback, pattern="log_start"))
    return log_app
# ===== ЗАПУСК ВСЕХ БОТОВ =====
async def main():
    # Инициализация базы данных
    init_db()
    logging.basicConfig(level=logging.INFO)
    
    # Создаем все приложения
    user_app = setup_user_bot()
    admin_app = setup_admin_bot()
    log_app = setup_log_bot()
    
    # Запускаем всех ботов параллельно
    await asyncio.gather(
        user_app.run_polling(allowed_updates=Update.ALL_TYPES),
        admin_app.run_polling(allowed_updates=Update.ALL_TYPES),
        log_app.run_polling(allowed_updates=Update.ALL_TYPES)
    )

if __name__ == "__main__":
    asyncio.run(main())
         