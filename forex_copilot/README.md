# 🎯 Forex Trading Co-Pilot

A non-autonomous, rules-based advisory assistant. It monitors market price action using **MetaTrader 5**, filters signals using hard-coded risk metrics, generates entry/SL/TP parameters, uses **Claude AI** to build explanation logic, and delivers setup alerts to your phone via **Telegram**.

> [!IMPORTANT]
> **Advisory-Only Safety Policy**
> This co-pilot is strictly read-only. It NEVER executes trades, requests broker order access, or touches your capital. You review suggestions on your phone and manually execute them in MetaTrader 5 or TradingView if you choose to.

---

## 🛠️ Step-by-Step Installation Guide (Beginner-Friendly)

Follow these steps to get your co-pilot up and running on your computer.

### Step 1: Install Python 3.11
Your computer needs a Python interpreter to execute the code. We recommend version 3.11 for stability.
1. Download Python 3.11 from the official site: [Python.org Downloads](https://www.python.org/downloads/release/python-3119/) (Select the installer matching your OS, e.g., Windows Installer 64-bit).
2. **CRITICAL STEP FOR WINDOWS**: During the installation wizard, check the box that says **"Add python.exe to PATH"** before clicking Install. This allows you to run Python from your command prompt.

### Step 2: Open a Terminal & Create a Virtual Environment
A virtual environment (`venv`) keeps the libraries needed for this project isolated so they do not conflict with other software on your PC.
1. Open your command terminal (on Windows, press `Win + R`, type `cmd`, and press Enter).
2. Navigate to your project folder:
   ```cmd
   cd c:\Users\admin\Documents\AI-Trading\forex_copilot
   ```
3. Create the virtual environment:
   ```cmd
   python -m venv venv
   ```
4. Activate the virtual environment:
   - **Windows (Command Prompt)**:
     ```cmd
     venv\Scripts\activate
     ```
   - **Windows (PowerShell)**:
     ```powershell
     .\venv\Scripts\activate
     ```
   *(You will see `(venv)` prepended to your command line, confirming activation).*

### Step 3: Install Required Libraries
Install the external packages declared in `requirements.txt`:
```cmd
pip install -r requirements.txt
```

---

## 🔑 Fetching Connection Credentials

The co-pilot requires three external connections to function. Let's set them up:

### 1. MetaTrader 5 Demo Account (Tickmill)
1. Download and install the **MetaTrader 5** terminal client onto your Windows PC.
2. Open MT5, click **File > Open an Account**.
3. Search for the broker **"Tickmill"** and select it.
4. Choose **Open a demo account to trade virtual money** (risk-free).
5. Complete the registrations. Write down the generated **Login (Account Number)**, **Master Password**, and **Server** (usually `Tickmill-Demo`).
6. Leave the MT5 terminal running on your computer.

### 2. Telegram Bot Token & Chat ID
To receive signals directly on your phone:
1. Open Telegram, search for **@BotFather** (the official bot builder).
2. Start a chat and send the command `/newbot`.
3. Follow the instructions to name your bot and choose a username.
4. BotFather will provide a secret **API Token** (e.g., `1234567890:ABCdef...`). Copy this.
5. Search for **@userinfobot** on Telegram, start a chat, and it will output your personal **chat_id** (a sequence of numbers). Copy this.
6. Open your new bot in Telegram and click **Start** so it has permission to message you.

### 3. Anthropic (Claude) API Key
1. Navigate to the [Anthropic Console](https://console.anthropic.com/).
2. Create an account, log in, and navigate to the **API Keys** section.
3. Click **Create Key**, name it `Forex Co-Pilot`, and copy the secret key starting with `sk-ant-`.

---

## ⚙️ Configuring the Co-Pilot

1. In your `forex_copilot/config/` folder, find the file named `credentials.example.py`.
2. Duplicate it or copy it and rename the copy to `credentials.py`.
3. Open `credentials.py` in a text editor (Notepad, VS Code) and insert your values:
   ```python
   MT5_LOGIN = 12345678              # Insert your MT5 Account Number
   MT5_PASSWORD = "YourPassword"     # Insert your MT5 Password
   MT5_SERVER = "Tickmill-Demo"      # Insert your Broker Server Name
   
   TELEGRAM_BOT_TOKEN = "12345:abc"  # Insert your @BotFather Token
   TELEGRAM_CHAT_ID = "987654321"    # Insert your User Chat ID
   
   ANTHROPIC_API_KEY = "sk-ant-..."  # Insert your Claude API Key
   ```
4. Save the file.

---

## 🚀 Running the Co-Pilot

Run the initialization checklist test:
```cmd
python main.py
```

If configured correctly, the co-pilot will log its progress in your terminal and send a message to your Telegram phone app:
> **✅ Co-pilot connected successfully**
