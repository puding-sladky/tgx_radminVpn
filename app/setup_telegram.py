"""Мастер настройки: python setup_telegram.py
Спрашивает токен бота, сам узнаёт ваш Telegram ID (вы просто пишете боту любое сообщение)
и записывает tg_config.json рядом с server.py."""
import json
import os
import time

import tgbot


def main():
    print("1) В Telegram откройте @BotFather, отправьте /newbot и скопируйте токен бота.")
    token = input("Вставьте токен и нажмите Enter: ").strip()
    if ":" not in token:
        return print("Это не похоже на токен (должно быть что-то вроде 123456:AA...).")
    bot = tgbot.TgBot(token, None, tgbot.load_config()["proxy"])
    try:
        me = bot._call("getMe", timeout=20)
        bot._call("deleteWebhook", timeout=20)
    except Exception as e:
        return print("Не удалось связаться с Telegram:", e,
                     "\nПроверьте токен и интернет (если Telegram заблокирован — добавьте proxy в tg_config.json).")
    print(f"\n2) Бот найден: @{me['username']}. Откройте его в Telegram и отправьте ему любое сообщение (например, «привет»).")
    print("   Жду до 3 минут…")
    owner, offset, end = None, 0, time.time() + 180
    while owner is None and time.time() < end:
        try:
            for u in bot._call("getUpdates", {"offset": offset, "timeout": 10}, timeout=25):
                offset = u["update_id"] + 1
                m = u.get("message") or {}
                if (m.get("chat") or {}).get("type") == "private" and (m.get("from") or {}).get("id"):
                    owner = m["from"]["id"]
                    name = m["from"].get("first_name", "")
                    break
        except Exception as e:
            print("Ошибка:", e)
            time.sleep(3)
    if owner is None:
        return print("Сообщение не пришло. Запустите скрипт ещё раз.")
    try:
        bot._call("getUpdates", {"offset": offset, "timeout": 0}, timeout=15)   # подтверждаем прочтение
    except Exception:
        pass
    cfg = {"bot_token": token, "owner_tg_id": owner, "proxy": tgbot.load_config()["proxy"]}
    path = os.path.join(tgbot.HERE, tgbot.CONFIG_NAME)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    print(f"\nГотово: владелец — {name} (ID {owner}). Настройки записаны в {path}")
    print("3) Перезапустите server.py, войдите в мессенджер → Настройки → Профиль → «Подтвердить через Telegram».")


if __name__ == "__main__":
    main()
