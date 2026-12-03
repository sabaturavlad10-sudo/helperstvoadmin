CHERNIHIV RP — SUPPORT BOT
==========================

WHAT IS INCLUDED
----------------
bot.py             Main Telegram bot
requirements.txt   Python libraries
.env.example       Example configuration
README.txt         This guide
data/              SQLite database is created automatically here

IMPORTANT BEFORE START
----------------------
1. The old bot token was exposed in chat. Revoke it in @BotFather:
   /mybots -> choose your bot -> API Token -> Revoke current token.
2. Create/use the NEW token and put it only in the .env file.
3. The Telegram links ending in 49771 and 49774 point to messages.
   They do NOT prove the forum topic IDs. You must enter the actual
   message_thread_id values in COMPLAINT_THREAD_ID and HELP_THREAD_ID.
4. The bot must be an administrator in the Telegram group and have
   permission to send messages in forum topics.
5. Players must press /start before the bot can send them private replies.
   Administrators must also press /start once if they need private bot chat;
   this version sends admin replies in the group topic, so the admin reply
   workflow itself does not require a private chat with the bot.

WINDOWS INSTALLATION
--------------------
1. Install Python 3.10 or newer from https://www.python.org/downloads/
   During installation, enable "Add Python to PATH".
2. Extract the project ZIP into a normal folder, for example:
   C:\ChernihivSupportBot
3. Open that folder in File Explorer.
4. Copy ".env.example" and rename the copy to ".env".
   Make sure Windows does not name it ".env.txt".
5. Open .env in Notepad and fill in:
      BOT_TOKEN=your_new_token
      GROUP_ID=-1003287952590
      COMPLAINT_THREAD_ID=actual_complaint_topic_id
      HELP_THREAD_ID=actual_help_topic_id
   Keep DB_PATH=data/support.sqlite3.
6. Open Command Prompt in the project folder:
   - In File Explorer click the address bar, type cmd, press Enter.
7. Install dependencies:
      py -m pip install -r requirements.txt
8. Start the bot:
      py bot.py
9. If you see "Chernihiv RP Support Bot is starting", the bot is running.
   Keep the terminal window open. Press Ctrl+C to stop it.

HOW TO FIND THE REAL FORUM TOPIC IDs
------------------------------------
The numbers 49771 and 49774 in the supplied t.me/c links are message IDs,
not necessarily forum topic IDs. Do not blindly paste them into .env.

Reliable way:
1. Make sure the group has Topics enabled and the bot is an administrator.
2. Send a temporary message inside the Жалобы topic and another inside
   the Хелперы topic.
3. Use a Telegram bot/API update inspection method to read
   message_thread_id from each message update. The value is the topic ID.
4. Put those values into COMPLAINT_THREAD_ID and HELP_THREAD_ID.

BOT FEATURES
------------
- /start main menu with complaint and helper request buttons.
- Step-by-step form: location, game username, Telegram username, description.
- Back and cancel buttons during form entry.
- Separate SQLite counters for complaints and helper requests.
- SQLite database and request/reply history are created automatically.
- Admin reply button; administrator's next text message in that same topic
  is delivered to the player in private.
- Player reply button sends the response to the original admin topic.
- Admin rights are checked before an admin reply is delivered.
- Custom Telegram emoji IDs supplied by the project owner are used in messages.
  Telegram clients may display fallback emoji if custom emoji are unavailable.

DATABASE BACKUP
---------------
The database is stored at data/support.sqlite3. Back up this file regularly.
If you delete it, request numbering starts over.

SECURITY
--------
- Never upload .env to GitHub.
- Never paste BOT_TOKEN into public chats or source code.
- .gitignore is included to keep .env and local database files out of Git.
