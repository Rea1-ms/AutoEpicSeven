**| English | [简体中文](README.md) | [Español](README_es.md) | [日本語](README_ja.md) |**

# AutoEpicSeven

Epic Seven automation script, based on the second-generation Alas framework and adapted from [StarRailCopilot](https://github.com/LmeSzinc/StarRailCopilot).

![gui](https://raw.githubusercontent.com/Rea1-ms/AutoEpicSeven/refs/heads/master/README.assets/gui_cn.png)

![setting](https://raw.githubusercontent.com/Rea1-ms/AutoEpicSeven/refs/heads/master/README.assets/setting_cn.png)

## Features

- **Farming**: Hunts, Spirit Altar, Episode 4 catalysts and Adin Specialty Change materials, the "Holy Maiden" side story 3-7, and urgent missions.
- **Rewards**: Complete daily missions, collect daily and monthly Sanctuary resources with smart storage, and claim Arena pass rewards, expiring mail, and pet gifts.
- **Summoning**: Use daily free summons and free Pet House opportunities automatically. ~~(Screenshot capture and recognition of summon results are still unreliable)~~.
- **Arena**: Farm Arena NPC opponents and claim weekly battle rewards.
- **Shop**: Buy daily and weekly items and Inheritance Shop items automatically.
- **Secret Shop**: Automatically refresh the shop to buy Covenant Bookmarks and Mystic Medals.
- **Guild**: Automate World Boss, detect and remind about Guild War attacks, donate blooms and penguins, claim weekly rewards, and buy weekly and monthly Guild Shop items.
- **Background Automation**: Start the emulator and game automatically, run stamina and daily tasks in the background, and view resources from the dashboard.
- **Events**: Updated as time allows.
- **Tools**: Helpers for Dimensional Exploration farming, buying penguins, equipment substat rerolls, and more. Updated as time allows.

## Installation

Download the portable Windows x64 app from a [published GitHub release](https://github.com/Rea1-ms/AutoEpicSeven/releases). See the [desktop guide](webapp/README.md) for download, startup, and build instructions.

Install `uv`, then run these commands from the project root to install the runtime dependencies and start the local web interface.

```shell
uv sync --locked --no-dev
uv run --no-sync gui.py --host 127.0.0.1
```

Keep the terminal open and visit [the local web interface](http://127.0.0.1:22669). If you changed the port, use the one shown in the startup log.

[Device support guide](https://github.com/LmeSzinc/AzurLaneAutoScript/wiki/Emulator_cn), supporting Windows, Mac, Linux, and various ways to run the script.

> **Why use an emulator?** When running the script on the desktop client, the game window must remain in the foreground. You probably do not want to lose mouse and keyboard control while it runs, so use an emulator.

## Development

- Reading the source code and commit history is recommended.
- Pull requests are welcome. Pick any area you are interested in.
- A dedicated skill is available; see [ALAS-Game-Porting-For-AutoEpicSeven](https://github.com/Rea1-ms/ALAS-Game-Porting-For-AutoEpicSeven).

> **How do I add multi-language or multi-server support?** Assets need to be adapted. Refer to the ["Adding a Button" section of the development documentation](https://github.com/LmeSzinc/AzurLaneAutoScript/wiki/4.1.-Detection-objects#%E6%B7%BB%E5%8A%A0%E4%B8%80%E4%B8%AA-button).

## About Alas

AES is built on the Honkai: Star Rail automation script [StarRailCopilot](https://github.com/LmeSzinc/StarRailCopilot).
