import json, os, re, subprocess, sys, time, urllib.request, urllib.error

URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
KEY = os.environ["ZHIPU_API_KEY"]
TASK = os.environ["TASK_TITLE"] + "\n\n" + os.environ.get("TASK_BODY", "")
ROOT = os.path.abspath("work")
os.makedirs(ROOT, exist_ok=True)
ENV = {"PATH": os.environ["PATH"], "HOME": ROOT, "LANG": "C.UTF-8"}

SYSTEM = """你是一名独自干活的工程师，运行在 GitHub 的 Ubuntu 服务器上。用户给了你一个任务，你要自己想办法做完，不要等任何人确认。
你的工作目录就是当前目录。服务器上有 python3、node、npm、zip、unzip、openssl、git、curl，可以联网安装工具。
你每一步只回复一个 JSON 对象，不要带任何其他文字。只有这四种：
{"tool":"bash","cmd":"要执行的命令"}
{"tool":"write","path":"相对路径","content":"文件完整内容"}
{"tool":"append","path":"相对路径","content":"要追加的内容"}
{"tool":"done","summary":"用中文写清楚做了什么、怎么用；如果缺少用户才能提供的东西，就写明需要什么","success":true}
规则：
1. 写完要运行验证，报错就看日志修到能跑。
2. 大文件分几次写，先 write 再 append。
3. 最后把成品（只要成品）放进 output 目录，其他中间文件不要放进去。
4. 不要 git 提交，不要动当前目录以外的东西。
5. 做完必须回复 done。success 为 false 表示没做成。"""


def ask(messages):
    body = json.dumps({"model": "glm-4.7-flash", "max_tokens": 16000, "messages": messages}).encode()
    last = ""
    for attempt in range(4):
        try:
            req = urllib.request.Request(URL, data=body, headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + KEY,
            })
            return json.loads(urllib.request.urlopen(req, timeout=600).read())["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as e:
            last = "HTTP %s %s" % (e.code, e.read().decode(errors="ignore")[:300])
        except Exception as e:
            last = str(e)
        time.sleep(5 * (attempt + 1))
    sys.exit("调用 AI 失败: " + last)


def parse(text):
    text = re.sub(r"^(?:json)?\s*|\s*$", "", text.strip())
    try:
        return json.loads(text)
    except ValueError:
        return json.loads(re.search(r"\{.*\}", re.S).group(0))


def inside(path):
    full = os.path.abspath(os.path.join(ROOT, path))
    if full != ROOT and not full.startswith(ROOT + os.sep):
        raise ValueError("只能操作当前目录里的文件")
    return full


with open("agent_summary.txt", "w", encoding="utf-8") as f:
    f.write("AI 没有做完这个任务，请打开仓库 Actions 里这次运行的日志查看原因。")

history = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": TASK}]
for step in range(1, 26):
    if sum(len(m["content"]) for m in history) > 350000:
        history = history[:2] + history[-16:]
    try:
        action = parse(ask(history))
    except Exception as e:
        history.append({"role": "assistant", "content": "(无法解析的回复)"})
        history.append({"role": "user", "content": "你上一条回复不是能解析的 JSON（%s），请只回复一个 JSON 对象。" % e})
        continue

    tool = action.get("tool")
    print("第 %d 步：%s" % (step, tool), flush=True)
    if tool == "done":
        summary = str(action.get("summary", ""))
        with open("agent_summary.txt", "w", encoding="utf-8") as f:
            f.write(summary)
        print(summary, flush=True)
        if not action.get("success", True):
            sys.exit(1)
        break

    try:
        if tool == "bash":
            r = subprocess.run(["bash", "-c", action["cmd"]], cwd=ROOT, env=ENV,
                               capture_output=True, text=True, errors="replace", timeout=900)
            result = "退出码：%d\n输出：\n%s%s" % (r.returncode, r.stdout[-3000:], r.stderr[-2000:])
        elif tool in ("write", "append"):
            full = inside(action["path"])
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "a" if tool == "append" else "w", encoding="utf-8") as f:
                f.write(action["content"])
            result = "已写入 %s（%d 个字符）" % (action["path"], len(action["content"]))
        else:
            raise ValueError("没有这种操作: %s" % tool)
    except subprocess.TimeoutExpired:
        result = "命令超过 15 分钟，已中止。"
    except Exception as e:
        result = "出错：%s" % e

    history.append({"role": "assistant", "content": json.dumps(action, ensure_ascii=False)})
    history.append({"role": "user", "content": result})
else:
    sys.exit("AI 用完了 25 步还没有做完。")
