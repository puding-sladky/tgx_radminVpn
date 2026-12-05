"""Управление аккаунтами из командной строки (запускать в папке с server_data.db).

  python manage.py list                 — все аккаунты
  python manage.py delete ник [ник...]  — удалить аккаунт(ы) вместе с сообщениями и личными чатами
  python manage.py ban ник / unban ник  — заблокировать / разблокировать
  python manage.py admin ник / unadmin ник — выдать / снять значок «А»
  python manage.py passwd ник           — сбросить пароль (выдаст новый; так можно вернуть доступ владельцу)
  python manage.py log                  — журнал действий владельца и админов

Лучше остановить сервер перед удалением: у тех, кто сейчас в сети, соединение останется открытым до перезапуска.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
from database import Database

DB_FILE = "server_data.db"


def main(argv):
    if len(argv) < 2 or argv[1] not in ("list", "delete", "ban", "unban", "admin", "unadmin", "passwd", "log"):
        print(__doc__)
        return 1
    if not os.path.exists(DB_FILE):
        print(f"Нет файла {DB_FILE} рядом со скриптом")
        return 1
    db = Database(DB_FILE)
    act = argv[1]
    if act == "list":
        for u in db.list_users():
            flags = (" [админ]" if u["badge"] == "admin" else "") + \
                    (" [БАН]" if u["banned"] else "")
            print(f"{u['username']:<22}{u['display_name']}{flags}")
        return 0
    if act == "log":
        import time
        for e in reversed(db.recent_log(100)):
            print(time.strftime("%d.%m %H:%M", time.localtime(e["ts"])), f"@{e['actor']}", e["action"],
                  ("@" + e["target"]) if e["target"] else "", e["details"])
        return 0
    if len(argv) < 3:
        print("Укажите ник")
        return 1
    for name in argv[2:]:
        row = db.get_user(name)
        if not row:
            print(f"{name}: не найден")
            continue
        if act == "delete":
            if input(f"Удалить @{row['username']} навсегда (сообщения и личные чаты тоже)? Введите ник для подтверждения: ").strip().lower() != row["username"].lower():
                print("Отменено")
                continue
            r = db.delete_user(row["id"])
            print(f"@{row['username']} удалён: сообщений {r['messages']}, групп передано {r['groups_moved']}, групп удалено {r['groups_deleted']}")
        elif act == "passwd":
            print(f"@{row['username']}: новый пароль {db.reset_password(row['id'])}  (старые входы сброшены)")
        elif act in ("ban", "unban"):
            db.set_banned(row["id"], act == "ban")
            print(f"@{row['username']}: " + ("заблокирован" if act == "ban" else "разблокирован"))
        else:
            db.set_admin(row["id"], act == "admin")
            print(f"@{row['username']}: " + ("теперь админ" if act == "admin" else "админ снят"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
