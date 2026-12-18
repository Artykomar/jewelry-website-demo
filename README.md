# Aurelune Studio — ювелирная мастерская

Двуязычная витрина часов и украшений на английском и традиционном китайском. Покупатель выбирает изделия из каталога или оставляет заявку на индивидуальную работу. В кабинете мастерской можно редактировать товары, остатки и статусы заказов.

![Витрина ювелирной мастерской Aurelune Studio](docs/storefront.png)

## Запуск на Windows

В PowerShell из корня проекта выполните команды. Для проверки использовался Python 3.14.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app init-db --demo
.\.venv\Scripts\python.exe -m flask --app app run
```

Откройте [витрину](http://127.0.0.1:5000), перейдите в **All pieces** и выберите изделие. Для пробной заявки используйте вымышленные контакты. Каталог и заказы сохраняются в локальной SQLite.

Для доступа в [кабинет мастерской](http://127.0.0.1:5000/admin/) создайте сотрудника во втором терминале из корня проекта. Команда предложит задать пароль.

```powershell
.\.venv\Scripts\python.exe -m flask --app app add-staff manager
```

## Код и проверки

Публичные маршруты Flask находятся в `app.py`, кабинет сотрудников в `admin.py`, шаблоны Jinja в `templates/`. Схема базы и демокаталог лежат в `db/`. Тесты проверяют оформление заказов и операции с каталогом.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```
