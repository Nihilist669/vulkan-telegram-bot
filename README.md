VulkanBot



Telegram-бот для расчёта параметров конвейерных лент. Проект выполнен в учебном стиле — с понятным кодом, подробными комментариями и чистой архитектурой без использования базы данных.



Возможности

Расчёты



Расчёт стыка ленты

Ввод: ширина (мм), количество слоёв.

Вывод: косина, ступени, итоговая длина стыка (мм).



Расчёт длины рулона

Ввод: наружный диаметр D (см), внутренний диаметр d (см), толщина t (мм).

Вывод: длина ленты в рулоне (м).





Классификация конвейерных лент



Бот показывает информацию по четырём категориям:



по материалу



по назначению



по типу поверхности



по конструкции



Каждый раздел оформлен в виде карточки с пояснениями.





История расчётов



история хранится локально в history.json;



каждый расчёт логируется со временем, входными данными и итогом;



вывод последних записей в удобном виде;



без применения базы данных.





Ограничение частоты использования



защита от спама: не более 6 расчётов в минуту на пользователя;



механизм реализован через скользящее окно и deque.





Логирование с ротацией



лог-файл: vulkanbot.log;



ротация: максимум 1 МБ, до 5 архивных копий;



логируется запуск, расчёты, ошибки и превышения лимитов.







UI / UX



проект использует reply-клавиатуру;



в коде предусмотрены защитные механизмы для Telegram-клиентов;



есть кнопки «Назад» и «Главное меню».







Запуск



1\. Установка зависимостей



Создай виртуальное окружение (опционально):



python -m venv venv

source venv/bin/activate  # или venv\\Scripts\\activate на Windows





Установка библиотек:



pip install -r requirements.txt







2\. Добавить токен



Создать файл .env рядом с bot.py:



BOT\_TOKEN=ваш\_токен\_бота







3\. Запуск бота

python vulkan.py





Бот работает через polling и не требует веб-хука.



Структура проекта

/project-folder/

│

├── vulkan.py            # основной файл бота

├── requirements.txt     # зависимости

├── .env.sample          # пример переменных окружения

├── history.json         # создаётся автоматически

├── vulkanbot.log        # лог-файл с ротацией

└── assets/              # изображения (опционально)

 



 

Требования



Python 3.10+



Telegram Bot API (через библиотеку aiogram 3.x)







Особенности



полностью автономный;



не требует установки Redis/БД;



включает обучающие пояснения к каждому блоку кода;



удобен для изучения aiogram и построения FSM.













VulkanBot



Telegram bot for calculating conveyor belt parameters. The project is built in an educational style with clean architecture, beginner-friendly code comments, and no external database dependency.



Features

Calculations



Belt splice calculation

Input: belt width (mm), number of layers.

Output: bevel, step length, total splice length (mm).



Roll length calculation

Input: outer diameter D (cm), inner diameter d (cm), thickness t (mm).

Output: estimated belt length in the roll (meters).



Conveyor belt classification



The bot provides structured reference information in four categories:



by material



by application



by surface type



by belt construction



Each section is presented as a nicely formatted text “card”.



Local calculation history



history stored in history.json;



each calculation includes timestamp, inputs, and results;



supports viewing latest entries;



no database required.



Rate limiting



Prevents spamming:



6 calculations per minute per user;



implemented via sliding window + deque.



Logging with rotation



log file: vulkanbot.log;



up to 1 MB per file, 5 rotated backups;



logs startup, errors, calculations, rate-limit triggers.



UI / UX



uses Telegram reply keyboard (not inline) for better accessibility;



includes “Back” and “Main Menu” navigation;



formatted output cards with emoji and clean structure.



Installation \& Setup

1\. Install dependencies

python -m venv venv

source venv/bin/activate  # or venv\\Scripts\\activate on Windows

pip install -r requirements.txt



2\. Configure environment variables



Create a .env file next to vulkan.py:



BOT\_TOKEN=your\_telegram\_bot\_token



3\. Run the bot

python vulkan.py





Works via polling — no webhook configuration required.



Project Structure

/project-folder/

│

├── vulkan.py            # main bot logic

├── requirements.txt     # project dependencies

├── .env.sample          # environment variable template

├── history.json         # created automatically

├── vulkanbot.log        # rotating log file

└── assets/              # optional folder for images

 

Requirements



Python 3.10+



aiogram 3.x





Highlights



fully standalone — no external database or services needed;



excellent as a learning project for aiogram and FSM;



includes spam protection, logging, history, and rich formatted output.

"# vulkan-telegram-bot" 
