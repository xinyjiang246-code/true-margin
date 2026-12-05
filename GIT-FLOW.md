# 上传规矩（GIT-FLOW）

这个仓库的改动会同时来自好几条线，而且常常是改了一半、顺序打乱。下面这套规矩只有一个目标：**main 上永远是一个能跑、能讲、能交的状态**，半成品只待在自己的分支里。

## 三条线，三个分支

| 你在干什么 | 在哪做 | 什么时候合回 main |
| --- | --- | --- |
| 改一条完整的链（比如售后重算） | `chain/售后重算` | 这条链自测通过、口径对得上 |
| 临时试错、改到一半 | 随便开 `chain/xxx` | 想合并时再说 |
| 只改错别字、修文档 | `main` 直接改 | 改完就推 |

开分支：

```zsh
scripts/new-chain.sh 售后重算      # 从最新 origin/main 拉出 chain/售后重算
```

收尾：

```zsh
scripts/finish-chain.sh chain/售后重算 "售后工时改成实测口径"
```

`finish-chain.sh` 会先跑体检，**体检不过就不动 main**。所以哪怕半成品分支还开着，main 也不会被污染。

## 每次上传都走同一个入口

```zsh
scripts/upload.sh "这次改了什么"
```

它按顺序做五件事，任何一步失败就停：

1. 体检（含 200 项单元测试、前端 `tsc --noEmit`）
2. `git fetch` 看远端有没有新提交
3. 提交本地改动
4. 落后就先 rebase（冲突会停住，不会强推覆盖别人）
5. 推送后核对本地 HEAD 和远端 HEAD 是否一致

不想用脚本也行，`git commit` / `git push` 会自动触发 `.githooks/` 里的钩子，跑同一套检查（`git config core.hooksPath` 已设为 `.githooks`）。

## 体检拦什么

`scripts/preflight.py`，阻断项按这个顺序看：

- **冲突残留**：`<<<<<<<`、`>>>>>>>` 没清干净
- **密钥泄露**：私钥、GitHub token、`sk-` 开头 Key、AWS Key、硬编码 `app_secret=`
- **不该进库的路径**：`node_modules/`、`__pycache__/`、`.DS_Store`、`data/oauth-token.json` 等
- **超大文件**：单文件 >50MB 直接失败（GitHub 硬限制），>10MB 提醒
- **语法**：`.py` 编译不过、`.json` 解析不了
- **空白错误**：`git diff --check`

提醒项不拦上传，但值得看一眼。

## 永远不会上传的东西

`.gitignore` 已经挡住：`node_modules/`、`__pycache__/`、`.DS_Store`、`.workbuddy/`、`.playwright-cli/`、`data/oauth-token.json`、`data/oauth-state.json`、`data/case-state.json`、`.env`、`*.zip`。

`data/reference/online-retail/Online Retail.xlsx`（22.6MB）会一起上传，克隆会稍慢；如果只是本地复现用，可以改成 Git LFS 或直接忽略。

## 出问题了怎么退

- 变基冲突想放弃：`git rebase --abort`
- 想让某个文件回到上次提交：`git checkout HEAD -- 路径`
- 想把整个工作区清到干净状态（会丢未提交改动）：`git stash -u` 先存起来，比 `reset --hard` 安全
- 想在旧提交上再开一条链：`git switch -c chain/xxx <提交号>`

## 一句话

改的时候随便乱，传的时候必须过体检；main 只收过检的东西。
