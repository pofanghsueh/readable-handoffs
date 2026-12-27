# Readable handoffs

**確保你看得到 Codex 的 agent 彼此說了什麼。** [English](README.md)

Codex 啟動子代理時，會把它們之間的訊息加密。你看得到 agent 有交談，卻看不到內容（[openai/codex#28058](https://github.com/openai/codex/issues/28058)）。子代理做錯事時，你查不出它收到了什麼指示。

這個外掛不讓這種訊息送出去。agent 必須先把訊息寫成檔案，然後只能送出路徑：

```
main 想用一則很長的加密訊息啟動 north            → 不送出
main 寫好 handoffs/1226-1632/main-to-north-1.md   → 你可以打開
main 送出「Read handoffs/1226-1632/main-to-north-1.md」→ 送出
```

照常使用原本的 Codex 就好：不必換成修改版、不必走代理，也沒有解密任何東西。

**如果你只在終端機用 Codex，請先看[比較省的做法](#其他做法)。** 只要改設定，不必裝外掛。

## 安裝

在終端機執行：

```
codex plugin marketplace add pofanghsueh/readable-handoffs
codex plugin add readable-handoffs@readable-handoffs
```

如果終端機說 `command not found: codex`，代表你用的是 ChatGPT 桌面 App 裡的 Codex。在 Mac 上，改用 App 裡附的那一份：

```
/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex plugin marketplace add pofanghsueh/readable-handoffs
/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex plugin add readable-handoffs@readable-handoffs
```

接著啟動 Codex，它會顯示「Hooks need review」。選 **Review hooks**，打開「Checking that you can read this message」，看過指令後按 `t` 信任，馬上生效。沒做這一步，外掛不會有任何作用。如果沒跳出詢問，就輸入 `/hooks`。桌面 App 則要重新啟動，再到「設定 > Hooks」裡找（這部分我們沒有實測）。

需要 Python 3.9 以上，macOS 或 Linux。

agent 第一次想送出加密訊息時，Codex 會顯示「Blocked by hook」。這是外掛在運作，agent 接著會自己寫好檔案並繼續。

## 查看對話

跟 Codex 說「給我看 agent 彼此說了什麼」。你會看到這樣的清單，完整對話則存成檔案：

```
Codex: 2 subagents, 7 messages and reports, 7 readable
  16:33:03  north_orders -> main: encrypted, text in handoffs/1226-1632/north_orders-to-main-1.md
  16:33:12  south_orders -> main: readable in the log
  ...
```

不透過 Codex 也行：把這個專案複製下來，在你的專案資料夾執行 `python3 <複製的位置>/skills/readable-handoffs/scripts/check_handoffs.py --save agent-conversation.md`。Claude Code 也能這樣看，它的訊息本來就以明文存在紀錄裡，所以不需要攔截。

## 原理

訊息內容是加密的，但長度看得到。只有長度剛好等於 `Read <路徑>` 的訊息才能通過，而且那必須是一個新檔案，檔名要寫明寄件人和收件人。通過時，外掛會記下檔案當時的內容，所以之後檔案被改，你仍查得到原文。

## 測試結果

2026 年 12 月 26 日，Codex 0.173.0-alpha.4.1，預設模型，macOS。規則都在每輪測試前寫定。

| | 訊息和回報 | 看得懂 |
|---|---|---|
| 沒裝外掛，長任務（4 個子代理），中途停止 | 11 | 0 |
| 有裝外掛，5 次任務，修正後再跑 4 次 | 190 | **190** |

- 最後一輪還把紀錄和原始日誌比對：寄件人、收件人和內容全部正確，也沒有子代理打開給別人的檔案。更早的一輪曾把兩份回報的寄件人弄反，已修正並加上測試。
- 安裝和信任 hook 都在空白的 Codex 資料夾測過，用的是自製的假模型：信任之前 hook 不會執行，信任之後加密訊息立刻被擋下。上面 9 次任務用的是真的模型，並以指令參數代替信任步驟。

2026 年 12 月 27 日，我們用 Codex 0.180.0-alpha.5.1 重做了一個小任務。Codex 仍然會加密這些訊息，外掛也仍然有效：2 次共 14 則訊息和回報全部看得懂。

## 限制

- **會多用 token 和時間。** 很小的任務約用掉 1.8 倍 token（大多是快取），時間也約 1.8 倍。
- **長度檢查不是證明。** 訊息多出約 15 個位元組以內看不出來，送出另一個長度相同的路徑也看不出來。
- 如果 agent 不能寫檔案，例如在唯讀的沙箱裡，它就不能傳訊息，會被要求自己完成工作。
- OpenAI 可能加入設定，到時就不需要這個外掛了。如果是格式改變，外掛會放行訊息，並警告你可能看不到內容。
- 檔案可能含有私人資訊。外掛會讓 `handoffs/` 不進入 git。分享對話前請先看過。
- 不包含 agent 的內部推理。

## 其他做法

**改用 Codex 舊版的多代理功能。** 舊版不會加密這些訊息。Codex 依照模型清單決定每個模型用哪一版，而你可以給它一份改過的清單。這個做法來自 [openai/codex#70943](https://github.com/openai/codex/issues/70943)。在終端機執行：

```
codex debug models --bundled | jq '(.models) |= map(.multi_agent_version = "v1")' > ~/.codex/models-v1.json
```

再到 `~/.codex/config.toml` 加上這些，模型和檔案的完整路徑換成你自己的：

```
model = "gpt-6-luna"
model_catalog_json = "/Users/you/.codex/models-v1.json"

[features]
multi_agent_v2 = false
```

我們用同一個小任務試過，設定只套用在那幾次執行：

| | 看得懂 | token | 時間 |
|---|---|---|---|
| 什麼都不改，1 次 | 2/7 | 18 萬 | 28 秒 |
| 舊版功能，2 次 | **12/12** | **12.6 萬、13.9 萬** | 22、32 秒 |
| 這個外掛，2 次 | **14/14** | 31 萬、29.6 萬 | 41、44 秒 |

- 這不是官方支援的設定，任何一次更新都可能讓它失效。每次更新後要重新產生清單，否則看不到新模型。
- 一定要自己指定 `model`。沒指定時，Codex 選了我們帳號不能用的模型，直接停止。
- 會失去新版多代理的新功能。桌面 App 我們沒測過。

[CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI) 有個選項可以直接移除加密，不會多用 token，但你所有的 Codex 流量都要經過那個代理。

## 測試

`python3 -m unittest discover -s tests` 使用自製的紀錄，不需要帳號。

MIT 授權。
